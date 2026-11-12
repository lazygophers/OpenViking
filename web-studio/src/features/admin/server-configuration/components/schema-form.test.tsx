// @vitest-environment jsdom
import {
  SCHEMA_TABS,
  SchemaSections,
} from '#/features/admin/server-configuration/components/schema-form'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

// Locale entries a test installs for the current case; cleared after every test.
let translations: Record<string, string | undefined> = {}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { defaultValue?: string }) =>
      translations[key] ?? options?.defaultValue ?? key,
    i18n: { resolvedLanguage: 'en' },
  }),
}))

// Pydantic emits `Optional[VLMConfig]` as an anyOf containing a self $ref; the form
// must degrade that field to the JSON editor instead of recursing forever.
const schema = {
  $defs: {
    VLMConfig: {
      type: 'object',
      properties: {
        name: { type: 'string' },
        backup: { anyOf: [{ $ref: '#/$defs/VLMConfig' }, { type: 'null' }] },
      },
    },
  },
  properties: {
    query_planner: { $ref: '#/$defs/VLMConfig' },
  },
}

describe('SchemaSections cyclic schema', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  it('stops recursion at self-referencing $refs and falls back to the JSON editor', () => {
    const { container } = render(
      <SchemaSections
        schema={schema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    // query_planner lives on the retrieval tab.
    fireEvent.click(screen.getByText('models.schemaTabRetrieval'))
    // query_planner unwraps to the VLMConfig object and renders its scalar fields.
    expect(screen.getByText('name').textContent).toBe('name')
    // The cyclic `backup` field degrades to the JSON editor (textarea)…
    expect(container.querySelectorAll('textarea').length).toBe(1)
    // …instead of nesting a fieldset for the referenced VLMConfig object.
    expect(container.querySelectorAll('fieldset').length).toBe(0)
  })

  it('still renders nested non-cyclic objects as fieldsets', () => {
    const nested = {
      properties: {
        section: {
          type: 'object',
          properties: {
            inner: {
              type: 'object',
              properties: { leaf: { type: 'string' } },
            },
            leaf: { type: 'string' },
          },
        },
      },
    }
    const { container } = render(
      <SchemaSections
        schema={nested}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    // Unlisted sections fall back to the last (advanced) tab.
    fireEvent.click(screen.getByText('models.schemaTabAdvanced'))
    expect(screen.getAllByText('leaf').length).toBe(2)
    expect(container.querySelectorAll('fieldset').length).toBe(1)
  })
})

// Top-level ov.conf keys like default_user are scalar sections: the form used to
// coerce them to `{}` and render the literal "[object Object]".
describe('SchemaSections scalar sections', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const scalarSchema = {
    properties: {
      default_user: {
        type: 'string',
        description: 'Default user identifier',
      },
    },
  }

  it('renders the stored scalar value and the schema description', () => {
    render(
      <SchemaSections
        schema={scalarSchema}
        content='{"default_user":"alice"}'
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    const input = screen.getByLabelText<HTMLInputElement>(
      'Default user identifier default_user',
    )
    expect(input.value).toBe('alice')
    expect(
      screen.getAllByText('Default user identifier').length,
    ).toBeGreaterThan(0)
  })

  it('emits a scalar replacement when a scalar section is edited', () => {
    const onChange = vi.fn()
    render(
      <SchemaSections
        schema={scalarSchema}
        content='{"default_user":"alice"}'
        edits={{}}
        disabled={false}
        onChange={onChange}
      />,
    )
    fireEvent.change(
      screen.getByLabelText('Default user identifier default_user'),
      {
        target: { value: 'bob' },
      },
    )
    expect(onChange).toHaveBeenCalledWith('default_user', 'bob')
  })
})

// Schema descriptions come from the backend in English; `settings.schemaDescriptions.*`
// localizes them per section/field path, `_` marking an object section's own description.
describe('SchemaSections description localization', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const localizedSchema = {
    properties: {
      default_user: {
        type: 'string',
        description: 'Default user identifier',
      },
      storage: {
        type: 'object',
        description: 'Configuration for storage backend.',
        properties: {
          workspace: { type: 'string', description: 'Local data storage path' },
        },
      },
    },
  }

  it('shows the translated description when a locale entry exists', () => {
    translations = {
      'schemaDescriptions.default_user': '默认用户标识',
      'schemaDescriptions.storage._': '存储后端配置。',
      'schemaDescriptions.storage.workspace': '本地数据存储路径',
    }
    render(
      <SchemaSections
        schema={localizedSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    expect(screen.getAllByText('默认用户标识').length).toBeGreaterThan(0)
    // storage lives on the storage tab.
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    expect(screen.getByText('存储后端配置。')).toBeTruthy()
    expect(screen.getByText('本地数据存储路径')).toBeTruthy()
    expect(screen.queryByText('Default user identifier')).toBeNull()
  })

  it('falls back to the raw backend description when no translation exists', () => {
    render(
      <SchemaSections
        schema={localizedSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    expect(
      screen.getAllByText('Default user identifier').length,
    ).toBeGreaterThan(0)
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    expect(screen.getByText('Configuration for storage backend.')).toBeTruthy()
    expect(screen.getByText('Local data storage path')).toBeTruthy()
  })
})

describe('SchemaSections group tabs', () => {
  afterEach(() => {
    cleanup()
  })

  it('renders only the active tab sections and switches on click', () => {
    const grouped = {
      properties: {
        server: {
          type: 'object',
          properties: { port: { type: 'integer' } },
        },
        oauth: {
          type: 'object',
          properties: { issuer: { type: 'string' } },
        },
      },
    }
    render(
      <SchemaSections
        schema={grouped}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    // General is active by default; server shows, oauth stays hidden.
    expect(screen.getByLabelText('port')).toBeTruthy()
    expect(screen.queryByLabelText('issuer')).toBeNull()
    fireEvent.click(screen.getByText('models.schemaTabAdvanced'))
    expect(screen.getByLabelText('issuer')).toBeTruthy()
    expect(screen.queryByLabelText('port')).toBeNull()
    // Model-tab sections are never rendered as schema sections.
    expect(screen.queryByText('vlm')).toBeNull()
    expect(screen.queryByText('embedding')).toBeNull()
  })

  it('places every section in exactly one tab', () => {
    const all = SCHEMA_TABS.flatMap((tab) => [...tab.sections])
    expect(new Set(all).size).toBe(all.length)
    // No tab is empty and the ids match the `schemaTab<Id>` locale keys.
    expect(SCHEMA_TABS.length).toBe(5)
    expect(SCHEMA_TABS.every((tab) => tab.sections.length > 0)).toBe(true)
  })

  it('keeps sections absent from the mapping on the last tab', () => {
    const unmapped = {
      properties: {
        default_user: { type: 'string' },
        brand_new_section: { type: 'string' },
      },
    }
    render(
      <SchemaSections
        schema={unmapped}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    expect(screen.queryByLabelText('brand_new_section')).toBeNull()
    fireEvent.click(screen.getByText('models.schemaTabAdvanced'))
    expect(screen.getByLabelText('brand_new_section')).toBeTruthy()
  })
})

// Retired fields are marked by `deprecated: true`, the backend's structured
// `x-deprecated` flag, or a description opening with "Deprecated" / "[Deprecated"
// or tagging "(Deprecated"; the form keeps them visible with a badge and never
// drops their stored values.
describe('SchemaSections deprecated fields', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const deprecatedSchema = {
    $defs: {
      TransactionConfig: {
        type: 'object',
        description:
          'Deprecated compatibility settings for legacy transaction fields.',
        properties: { lock_timeout: { type: 'integer' } },
      },
      PathLockConfig: {
        type: 'object',
        description: 'RAGFS path lock.',
        properties: {
          lock_timeout_secs: {
            type: 'number',
            description: 'Deprecated internal field.',
          },
          lock_expire_secs: { type: 'number' },
        },
      },
    },
    properties: {
      default_user: { type: 'string', description: 'Default user identifier' },
      default_agent: {
        anyOf: [{ type: 'string' }, { type: 'null' }],
        'x-deprecated': true,
      },
      service_name: { type: 'string', deprecated: true },
      storage: {
        type: 'object',
        // Mentions a deprecated field without being deprecated itself.
        description:
          'Storage. `workspace` overrides the deprecated `path` fields.',
        properties: {
          workspace: { type: 'string', description: 'Local data storage path' },
          port: {
            type: 'integer',
            description: '[Deprecated] Legacy AGFS service port.',
          },
          backend: {
            type: 'string',
            description:
              "Backend provider (Deprecated, use 'provider' instead)",
          },
          transaction: {
            $ref: '#/$defs/TransactionConfig',
            description: 'Transaction mechanism configuration',
          },
          pathlock: { $ref: '#/$defs/PathLockConfig' },
          legacy: {
            type: 'object',
            properties: { mode: { type: 'string', deprecated: true } },
          },
        },
      },
    },
  }
  const stored = {
    default_agent: 'legacy',
    storage: {
      workspace: '/data',
      port: 1833,
      backend: 'local',
      transaction: { lock_timeout: 5 },
      pathlock: { lock_timeout_secs: 1 },
      legacy: { mode: 'http' },
    },
  }

  function renderStorage(onChange = vi.fn()) {
    const view = render(
      <SchemaSections
        schema={deprecatedSchema}
        content={JSON.stringify(stored)}
        edits={{}}
        disabled={false}
        onChange={onChange}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    return view
  }

  it('shows deprecated sections and fields with a badge', () => {
    const { container } = renderStorage()
    // Each deprecated node renders the badge; the storage section itself only
    // mentions deprecation, so it must not carry one. Storage shows port,
    // backend, the transaction object, pathlock.lock_timeout_secs and
    // legacy.mode.
    expect(screen.getAllByText('models.schemaDeprecated').length).toBe(5)
    // Fields stay visible and editable: the key name is the legacy name and the
    // accessible name is "<first sentence> <key>".
    expect(
      screen.getByLabelText('[Deprecated] Legacy AGFS service port. port'),
    ).toBeTruthy()
    expect(
      screen.getByLabelText(
        "Backend provider (Deprecated, use 'provider' instead) backend",
      ),
    ).toBeTruthy()
    expect(screen.getByText('transaction')).toBeTruthy()
    expect(screen.getByText('legacy')).toBeTruthy()
    expect(
      screen.getByLabelText('Deprecated internal field. lock_timeout_secs'),
    ).toBeTruthy()
    expect(container.querySelectorAll('fieldset').length).toBe(3)
    fireEvent.click(screen.getByText('models.schemaTabGeneral'))
    expect(screen.getByLabelText('default_agent')).toBeTruthy()
    // service_name and default_agent each carry the badge on the General tab.
    expect(screen.getAllByText('models.schemaDeprecated').length).toBe(2)
    expect(screen.getByLabelText('service_name')).toBeTruthy()
  })

  it('keeps sections and fields that only mention deprecation', () => {
    renderStorage()
    expect(screen.getByText('Storage.')).toBeTruthy()
    expect(
      screen.getByText('`workspace` overrides the deprecated `path` fields.'),
    ).toBeTruthy()
    expect(
      screen.getByLabelText('Local data storage path workspace'),
    ).toBeTruthy()
    expect(screen.getByText('pathlock')).toBeTruthy()
    expect(screen.getByLabelText('lock_expire_secs')).toBeTruthy()
    fireEvent.click(screen.getByText('models.schemaTabGeneral'))
    expect(
      screen.getByLabelText('Default user identifier default_user'),
    ).toBeTruthy()
  })

  it('keeps stored deprecated values when another field is saved', () => {
    const onChange = vi.fn()
    renderStorage(onChange)
    fireEvent.change(
      screen.getByLabelText('Local data storage path workspace'),
      {
        target: { value: '/srv' },
      },
    )
    expect(onChange).toHaveBeenCalledWith('storage', {
      ...stored.storage,
      workspace: '/srv',
    })
  })
})

describe('SchemaSections nested object descriptions', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  it('renders a nested object description from its `_` locale key', () => {
    translations = {
      'schemaDescriptions.server.identity.role._': '角色映射配置。',
    }
    render(
      <SchemaSections
        schema={{
          $defs: {
            RoleMappingConfig: {
              type: 'object',
              description: 'Role mapping configuration.',
              properties: { source: { type: 'string' } },
            },
          },
          properties: {
            server: {
              type: 'object',
              properties: {
                identity: {
                  type: 'object',
                  properties: { role: { $ref: '#/$defs/RoleMappingConfig' } },
                },
              },
            },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    expect(screen.getByText('角色映射配置。')).toBeTruthy()
    expect(screen.queryByText('Role mapping configuration.')).toBeNull()
  })
})

describe('SchemaSections labels', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  it('labels fields with the first description sentence and keeps the key secondary', () => {
    render(
      <SchemaSections
        schema={{
          properties: {
            server: {
              type: 'object',
              properties: {
                port: {
                  type: 'integer',
                  description: 'Listen port, e.g. 1933. Restart required.',
                },
                host: { type: 'string', description: '监听地址。仅本机。' },
                mode: { type: 'string' },
              },
            },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    // "e.g." does not end the first sentence; the remainder stays below once.
    expect(screen.getByLabelText('Listen port, e.g. 1933. port')).toBeTruthy()
    expect(screen.getAllByText('Restart required.').length).toBe(1)
    expect(screen.getByLabelText('监听地址。 host')).toBeTruthy()
    expect(screen.getAllByText('仅本机。').length).toBe(1)
    expect(screen.queryAllByText('监听地址。仅本机。').length).toBe(0)
    // Without a description the key is the label.
    expect(screen.getByLabelText('mode')).toBeTruthy()
    expect(screen.getByText('port').className).toContain(
      'text-muted-foreground',
    )
  })

  // Visible copies of a text, ignoring screen-reader-only labels.
  const visible = (text: string) =>
    screen.queryAllByText(text).filter((node) => !node.closest('.sr-only'))

  it('shows a scalar section description only in the section title', () => {
    render(
      <SchemaSections
        schema={{
          properties: {
            auto_generate_l1: {
              type: 'boolean',
              description: 'Generate L1 overviews automatically.',
            },
            default_search_limit: { type: 'integer' },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabGeneral'))
    expect(visible('Generate L1 overviews automatically.').length).toBe(1)
    expect(visible('default_search_limit').length).toBe(1)
    // The inner control keeps the full accessible name (the switch and its hidden input).
    expect(
      screen.getAllByLabelText(
        'Generate L1 overviews automatically. auto_generate_l1',
      ).length,
    ).toBeGreaterThan(0)
    expect(screen.getByLabelText('default_search_limit')).toBeTruthy()
  })

  it('keeps visible labels on fields inside object sections', () => {
    render(
      <SchemaSections
        schema={{
          properties: {
            server: {
              type: 'object',
              description: 'Server settings.',
              properties: {
                port: { type: 'integer', description: 'Listen port.' },
              },
            },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    expect(visible('Listen port.').length).toBe(1)
    expect(visible('Server settings.').length).toBe(1)
  })

  it('keeps the description of a cyclic $ref field on its JSON editor', () => {
    render(
      <SchemaSections
        schema={{
          ...schema,
          $defs: {
            VLMConfig: {
              ...schema.$defs.VLMConfig,
              properties: {
                ...schema.$defs.VLMConfig.properties,
                backup: {
                  ...schema.$defs.VLMConfig.properties.backup,
                  description: 'Backup VLM configuration.',
                },
              },
            },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabRetrieval'))
    expect(
      screen.getByLabelText('Backup VLM configuration. backup'),
    ).toBeTruthy()
  })
})

// Pydantic emits enums and booleans in several shapes; each must reach a select or a
// switch instead of a text input or the JSON editor.
describe('SchemaSections enum and boolean shapes', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const shapes = {
    $defs: { Mode: { enum: ['fast', 'slow'], type: 'string' } },
    properties: {
      server: {
        type: 'object',
        properties: {
          optional_enum: {
            anyOf: [{ enum: ['x', 'y'], type: 'string' }, { type: 'null' }],
          },
          ref_enum: { $ref: '#/$defs/Mode' },
          all_of_enum: { allOf: [{ $ref: '#/$defs/Mode' }] },
          literal: { const: 60, type: 'integer' },
          literal_union: {
            anyOf: [
              { const: 'a', type: 'string' },
              { const: 'b', type: 'string' },
            ],
          },
          array_bool: { type: ['boolean', 'null'] },
          optional_bool: { anyOf: [{ type: 'boolean' }, { type: 'null' }] },
          // Secret marking goes by key name; a boolean still renders as a switch.
          forward_api_key: {
            anyOf: [{ type: 'boolean' }, { type: 'null' }],
            format: 'password',
          },
        },
      },
    },
  }

  const renderShapes = (onChange = vi.fn(), content = '{}') => {
    const view = render(
      <SchemaSections
        schema={shapes}
        content={content}
        edits={{}}
        disabled={false}
        onChange={onChange}
      />,
    )
    fireEvent.click(screen.getByText('server'))
    return view
  }

  it('renders enums as selects and booleans as switches', () => {
    const { container } = renderShapes()
    expect(
      container.querySelectorAll(
        'input:not([type=hidden]):not([aria-hidden=true])',
      ).length,
    ).toBe(0)
    expect(container.querySelectorAll('textarea').length).toBe(0)
    expect(screen.getAllByRole('combobox').length).toBe(5)
    expect(screen.getAllByRole('switch').length).toBe(3)
  })

  it('emits the original enum value type and clears optional enums to null', async () => {
    const onChange = vi.fn()
    renderShapes(onChange)
    fireEvent.click(screen.getByLabelText('literal'))
    fireEvent.click(await screen.findByRole('option', { name: '60' }))
    expect(onChange).toHaveBeenLastCalledWith('server', { literal: 60 })
    fireEvent.click(screen.getByLabelText('optional_enum'))
    fireEvent.click(
      await screen.findByRole('option', { name: 'models.schemaUnset' }),
    )
    expect(onChange).toHaveBeenLastCalledWith('server', {
      optional_enum: null,
    })
  })

  it('emits booleans and clears optional booleans to null', () => {
    const onChange = vi.fn()
    renderShapes(onChange, '{"server": {"optional_bool": true}}')
    fireEvent.click(screen.getByRole('switch', { name: 'array_bool' }))
    expect(onChange).toHaveBeenLastCalledWith('server', {
      optional_bool: true,
      array_bool: true,
    })
    fireEvent.click(
      screen.getByRole('button', { name: 'models.schemaUnset optional_bool' }),
    )
    expect(onChange).toHaveBeenLastCalledWith('server', {
      optional_bool: null,
    })
  })
})

describe('SchemaSections restart-required badge', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  // The backend flags fields captured at startup with `x-restart-required`, beside a
  // $ref (object section), on an anyOf (optional field) or on a plain leaf.
  const restartSchema = {
    $defs: {
      StorageConfig: {
        type: 'object',
        properties: { workspace: { type: 'string' } },
      },
      ServerConfig: {
        type: 'object',
        properties: {
          port: { type: 'integer', 'x-restart-required': true },
          cors: {
            anyOf: [{ type: 'string' }, { type: 'null' }],
            'x-restart-required': true,
          },
          root_api_key: { anyOf: [{ type: 'string' }, { type: 'null' }] },
        },
      },
    },
    properties: {
      storage: { $ref: '#/$defs/StorageConfig', 'x-restart-required': true },
      server: { $ref: '#/$defs/ServerConfig' },
    },
  }

  it('labels flagged sections and fields, and only those', () => {
    translations = { 'models.schemaRestartRequired': '需重启' }
    render(
      <SchemaSections
        schema={restartSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    // server lives on the General tab (shown first); port and cors are flagged.
    const general = screen
      .getAllByText('需重启')
      .map(
        (badge) =>
          badge.closest('[data-slot="field"], details')?.textContent ?? '',
      )
    expect(general).toHaveLength(2)
    expect(general.some((text) => text.includes('port'))).toBe(true)
    expect(general.some((text) => text.includes('cors'))).toBe(true)
    expect(general.some((text) => text.includes('root_api_key'))).toBe(false)
    // storage (Storage tab) is flagged as a whole section.
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    const summary = screen.getByText('需重启').closest('summary')
    expect(summary?.textContent).toContain('storage')
  })
})

// The backend marks fixed-value fields with enums; `x-enum-editable` fields stay
// free-form (custom dotted vectordb backends, VLM provider names) and render a
// combobox with suggestions instead of a closed select.
describe('SchemaSections editable enum suggestions', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const suggestionsSchema = {
    $defs: {
      StorageConfig: {
        type: 'object',
        properties: {
          backend: {
            type: 'string',
            enum: ['local', 'cuvs', 'http'],
            'x-enum-editable': true,
            default: 'local',
            description: 'VectorDB backend type',
          },
          provider: {
            type: 'string',
            enum: ['file', 'mysql'],
            default: 'file',
            description: 'Store backend provider',
          },
        },
      },
    },
    properties: {
      storage: { $ref: '#/$defs/StorageConfig' },
    },
  }

  it('renders editable enums as a combobox and closed enums as a select', () => {
    render(
      <SchemaSections
        schema={suggestionsSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    // The editable backend field keeps its text input…
    expect(screen.getByLabelText('VectorDB backend type backend')).toBeTruthy()
    // …while the strictly validated provider stays a closed select.
    expect(
      screen.getByRole('combobox', { name: /Store backend provider/ }),
    ).toBeTruthy()
    expect(
      screen.queryByRole('combobox', { name: /VectorDB backend type/ }),
    ).toBeNull()
  })

  it('picks a suggestion and accepts free input on editable enums', () => {
    translations['models.schemaSuggestions'] = 'Suggestions'
    const onChange = vi.fn()
    render(
      <SchemaSections
        schema={suggestionsSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={onChange}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    fireEvent.click(screen.getByRole('button', { name: 'Suggestions backend' }))
    fireEvent.click(screen.getByRole('option', { name: 'cuvs' }))
    expect(onChange).toHaveBeenCalledWith('storage', { backend: 'cuvs' })
    fireEvent.change(screen.getByLabelText('VectorDB backend type backend'), {
      target: { value: 'custom.module.Backend' },
    })
    expect(onChange).toHaveBeenLastCalledWith('storage', {
      backend: 'custom.module.Backend',
    })
  })

  it('shows a stored custom value in the combobox input', () => {
    render(
      <SchemaSections
        schema={suggestionsSchema}
        content='{"storage": {"backend": "custom.module.Backend"}}'
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    expect(
      screen.getByLabelText<HTMLInputElement>('VectorDB backend type backend')
        .value,
    ).toBe('custom.module.Backend')
  })
})

// Schema `default` values surface as a hint line under each field; an explicit
// null default means "unset, use the built-in default".
describe('SchemaSections default value hints', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const defaultSchema = {
    properties: {
      auto_generate_l1: {
        type: 'boolean',
        default: true,
        description: 'Generate L1 overviews automatically.',
      },
      language_fallback: {
        anyOf: [{ type: 'string' }, { type: 'null' }],
        default: null,
        description: 'Fallback language.',
      },
      service_name: { type: 'string' },
    },
  }

  it('renders concrete defaults, unset defaults, and skips missing ones', () => {
    translations = {
      'models.schemaDefault': 'Default: {{value}}',
      'models.schemaDefaultUnset': 'Default: unset (built-in default)',
    }
    render(
      <SchemaSections
        schema={defaultSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabGeneral'))
    expect(screen.getByText('Default: true')).toBeTruthy()
    expect(screen.getByText('Default: unset (built-in default)')).toBeTruthy()
    // A field without a schema default shows no hint line.
    expect(screen.getAllByText(/^Default: /)).toHaveLength(2)
  })

  it('shows default hints on enum selects and comboboxes too', () => {
    translations = {
      'models.schemaDefault': 'Default: {{value}}',
      'models.schemaDefaultUnset': 'Default: unset (built-in default)',
    }
    render(
      <SchemaSections
        schema={{
          properties: {
            storage: {
              type: 'object',
              properties: {
                backend: {
                  type: 'string',
                  enum: ['local', 'http'],
                  'x-enum-editable': true,
                  default: 'local',
                },
                provider: {
                  type: 'string',
                  enum: ['file', 'mysql'],
                  default: 'file',
                },
              },
            },
          },
        }}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabStorage'))
    expect(screen.getAllByText('Default: local').length).toBe(1)
    expect(screen.getAllByText('Default: file').length).toBe(1)
  })
})

// The built-in local model status card (model-discovery) shows in the rerank and
// query_planner schema sections too, when their provider resolves to local.
const { localModelsMock } = vi.hoisted(() => ({ localModelsMock: vi.fn() }))
vi.mock(
  '#/features/admin/server-configuration/lib/config-file-api',
  async (importOriginal) => {
    const actual = await importOriginal()
    return {
      ...actual,
      createConfigFileApi: () => ({ localModels: localModelsMock }),
    }
  },
)
vi.mock('#/features/connection/hooks/use-app-connection', () => ({
  useAppConnection: () => ({
    connection: { baseUrl: 'http://test', accountId: 'default' },
    serverMode: 'trusted',
  }),
}))

describe('SchemaSections local model status card', () => {
  afterEach(() => {
    translations = {}
    localModelsMock.mockReset()
    cleanup()
  })

  const retrievalSchema = {
    properties: {
      rerank: {
        type: 'object',
        properties: {
          provider: { type: 'string' },
          model: { type: 'string' },
        },
      },
      query_planner: {
        type: 'object',
        properties: {
          provider: { type: 'string' },
          model: { type: 'string' },
        },
      },
    },
  }

  const localStatus = {
    models: [
      {
        kind: 'rerank',
        model_name: 'rerank-model',
        filename: 'rerank.gguf',
        download_url: 'https://example/rerank.gguf',
        dimension: null,
        sha256: 'abc',
        cache: {
          exists: true,
          path: '/cache/rerank.gguf',
          size_bytes: 2048,
          sha256_valid: true,
        },
        download: { state: 'idle' },
        in_use: false,
      },
    ],
    llama_runtime_available: true,
  }

  it('renders the card in rerank and query_planner sections for local providers', async () => {
    translations = {
      'models.localModels.title': 'Built-in local models',
      'models.localModels.cached': 'Cached',
    }
    localModelsMock.mockResolvedValue(localStatus)
    render(
      <SchemaSections
        schema={retrievalSchema}
        content='{"rerank":{"provider":"local"},"query_planner":{"provider":"local"}}'
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabRetrieval'))
    expect(await screen.findAllByText('Built-in local models')).toHaveLength(2)
    expect(screen.getAllByText('Cached · 2 KB').length).toBe(2)
  })

  it('does not render the card for non-local providers', async () => {
    translations = { 'models.localModels.title': 'Built-in local models' }
    localModelsMock.mockResolvedValue(localStatus)
    render(
      <SchemaSections
        schema={retrievalSchema}
        content='{"rerank":{"provider":"openai"},"query_planner":{"provider":"openai"}}'
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabRetrieval'))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(screen.queryByText('Built-in local models')).toBeNull()
  })
})

describe('SchemaSections parser base fields', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  const parserSchema = {
    properties: {
      image: {
        type: 'object',
        description: 'Image parsing configuration',
        properties: {
          enabled: {
            type: 'boolean',
            description: 'Whether this parser is enabled.',
          },
          max_content_length: {
            type: ['integer', 'null'],
            description: 'Characters per processing batch.',
          },
          encoding: {
            type: ['string', 'null'],
            description: 'Preferred encoding.',
          },
          enable_vlm: {
            type: 'boolean',
            description: 'Whether to use the VLM.',
          },
        },
      },
      markdown: {
        type: 'object',
        description: 'Markdown parsing configuration',
        properties: {
          max_content_length: {
            type: ['integer', 'null'],
            description: 'Characters per processing batch.',
          },
        },
      },
    },
  }

  it('hides base fields the section parser never reads', () => {
    render(
      <SchemaSections
        schema={parserSchema}
        content="{}"
        edits={{}}
        disabled={false}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabParsing'))
    // image never reads max_content_length / encoding; markdown does (markdown.py:446).
    expect(screen.getAllByLabelText(/max_content_length/)).toHaveLength(1)
    expect(screen.queryByLabelText(/encoding/)).toBeNull()
    expect(screen.getByRole('switch', { name: /enable_vlm/ })).toBeTruthy()
  })

  it('keeps stored hidden base values when another field is saved', () => {
    const onChange = vi.fn()
    render(
      <SchemaSections
        schema={parserSchema}
        content={JSON.stringify({
          image: {
            max_content_length: 5000,
            encoding: 'utf-8',
            enable_vlm: true,
          },
        })}
        edits={{}}
        disabled={false}
        onChange={onChange}
      />,
    )
    fireEvent.click(screen.getByText('models.schemaTabParsing'))
    fireEvent.click(screen.getByRole('switch', { name: /enable_vlm/ }))
    expect(onChange).toHaveBeenCalledWith('image', {
      max_content_length: 5000,
      encoding: 'utf-8',
      enable_vlm: false,
    })
  })
})
