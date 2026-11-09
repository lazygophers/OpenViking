// @vitest-environment jsdom
import { SchemaSections } from '#/features/admin/server-configuration/components/schema-form'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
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
  afterEach(cleanup)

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
    expect(screen.getAllByText('leaf').length).toBe(2)
    expect(container.querySelectorAll('fieldset').length).toBe(1)
  })
})

// Top-level ov.conf keys like default_user are scalar sections: the form used to
// coerce them to `{}` and render the literal "[object Object]".
describe('SchemaSections scalar sections', () => {
  afterEach(cleanup)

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
