// @vitest-environment jsdom
import { ModelFields } from '#/features/admin/server-configuration/components/model-fields'
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { defaultValue?: string }) =>
      translations[key] ?? options?.defaultValue ?? key,
    i18n: { resolvedLanguage: 'en' },
  }),
}))

// Locale entries a test installs for the current case; cleared after every test.
let translations: Record<string, string | undefined> = {}

// Embedding policy fields render through ModelFields (server-configuration.tsx
// `policies`); restart-only fields like max_concurrent must carry the badge there
// too, not only in the schema form.
describe('ModelFields restart-required badge', () => {
  afterEach(() => {
    translations = {}
    cleanup()
  })

  it('labels restart-only policy fields, and only those', () => {
    translations = { 'models.schemaRestartRequired': '需重启' }
    render(
      <ModelFields
        fields={[
          { key: 'max_retries', type: 'number', min: 0 },
          { key: 'max_concurrent', type: 'number', min: 1, restart: true },
        ]}
        value={{ max_retries: 3, max_concurrent: 8 }}
        onChange={vi.fn()}
      />,
    )
    expect(screen.getAllByText('需重启').length).toBe(1)
    expect(screen.getByText('models.fields.max_concurrent')).toBeTruthy()
    expect(screen.getByText('models.fields.max_retries')).toBeTruthy()
  })
})
