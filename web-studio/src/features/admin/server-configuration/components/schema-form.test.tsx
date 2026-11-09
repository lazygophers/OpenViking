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
    const input = screen.getByLabelText<HTMLInputElement>('default_user')
    expect(input.value).toBe('alice')
    expect(screen.getAllByText('Default user identifier').length).toBeGreaterThan(0)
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
    fireEvent.change(screen.getByLabelText('default_user'), {
      target: { value: 'bob' },
    })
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
    expect(screen.getAllByText('Default user identifier').length).toBeGreaterThan(0)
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
