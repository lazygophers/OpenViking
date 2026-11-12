// @vitest-environment jsdom
import {
  ModelFields,
  bindingFields,
} from '#/features/admin/server-configuration/components/model-fields'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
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

// Provider options come from the backend schema enums (single source of truth);
// the form has no built-in provider list.
describe('ModelFields provider options from the backend schema', () => {
  afterEach(() => {
    cleanup()
  })

  it('builds the provider field from the passed provider options', () => {
    const fields = bindingFields('vlm', 'openai', ['alpha', 'beta'])
    expect(fields[0]).toEqual({
      key: 'provider',
      options: ['alpha', 'beta'],
      required: true,
    })
  })

  it('renders the passed options in the provider select', () => {
    render(
      <ModelFields
        fields={bindingFields('embedding', 'volcengine', ['alpha', 'beta'])}
        value={{ provider: 'beta' }}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByLabelText('models.fields.provider'))
    expect(screen.getByRole('option', { name: 'alpha' })).toBeTruthy()
    expect(screen.getByRole('option', { name: 'beta' })).toBeTruthy()
    expect(screen.queryByRole('option', { name: 'volcengine' })).toBeNull()
  })
})

// Ticket 04: provider model discovery + built-in local model status card.
const {
  availableModelsMock,
  localModelsMock,
} = vi.hoisted(() => ({
  availableModelsMock: vi.fn(),
  localModelsMock: vi.fn(),
}))
vi.mock(
  '#/features/admin/server-configuration/lib/config-file-api',
  async (importOriginal) => {
    const actual = await importOriginal<typeof import('#/features/admin/server-configuration/lib/config-file-api')>()
    return {
      ...actual,
      createConfigFileApi: () => ({
        availableModels: availableModelsMock,
        localModels: localModelsMock,
      }),
    }
  },
)
vi.mock('#/features/connection/hooks/use-app-connection', () => ({
  useAppConnection: () => ({
    connection: { baseUrl: 'http://test', accountId: 'default' },
    serverMode: 'trusted',
  }),
}))

describe('ModelFields available-models discovery', () => {
  afterEach(() => {
    translations = {}
    availableModelsMock.mockReset()
    cleanup()
  })

  it('fetches the provider model list and picking one fills the model field', async () => {
    translations = {
      'models.fields.model': 'Model ID',
      'models.fields.provider': 'Provider',
      'models.fetchModels.action': 'Read available models',
      'models.fetchModels.fetching': 'Reading…',
    }
    availableModelsMock.mockResolvedValue({
      ok: true,
      models: ['m-one', 'm-two'],
    })
    const onChange = vi.fn()
    render(
      <ModelFields
        kind="vlm"
        fields={bindingFields('vlm', 'openai', ['openai'])}
        value={{ provider: 'openai', api_base: 'https://api.example.com/v1' }}
        onChange={onChange}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Read available models' }))
    expect(await screen.findByRole('button', { name: 'm-one' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'm-two' }))
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ model: 'm-two' }),
    )
  })

  it('shows the fetch error for an unreachable provider backend', async () => {
    translations = {
      'models.fields.model': 'Model ID',
      'models.fields.provider': 'Provider',
      'models.fetchModels.action': 'Read available models',
      'models.fetchModels.failed': 'Read failed',
    }
    availableModelsMock.mockResolvedValue({ ok: false, code: 'network' })
    render(
      <ModelFields
        kind="vlm"
        fields={bindingFields('vlm', 'openai', ['openai'])}
        value={{ provider: 'openai', api_base: 'http://127.0.0.1:1' }}
        onChange={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Read available models' })
    )
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByRole('alert').textContent).toContain('network')
  })
})

describe('ModelFields built-in local model status card', () => {
  afterEach(() => {
    translations = {}
    localModelsMock.mockReset()
    cleanup()
  })

  it('renders cache and download state for a local embedding provider', async () => {
    translations = {
      'models.fields.provider': 'Provider',
      'models.fields.model': 'Model ID',
      'models.fields.api_key': 'API Key',
      'models.localModels.title': 'Built-in local models',
      'models.localModels.cached': 'Cached',
      'models.localModels.notCached': 'Not downloaded yet',
      'models.localModels.downloading': 'Downloading',
      'models.localModels.inUse': 'In use',
    }
    localModelsMock.mockResolvedValue({
      models: [
        {
          kind: 'embedding',
          model_name: 'dense-model',
          filename: 'dense.gguf',
          download_url: 'https://example/dense.gguf',
          dimension: 512,
          sha256: null,
          cache: { exists: true, path: '/cache/dense.gguf', size_bytes: 2048, sha256_valid: true },
          download: { state: 'idle' },
          in_use: true,
        },
        {
          kind: 'rerank',
          model_name: 'rerank-model',
          filename: 'rerank.gguf',
          download_url: 'https://example/rerank.gguf',
          dimension: null,
          sha256: 'abc',
          cache: { exists: false, path: '/cache/rerank.gguf', size_bytes: null, sha256_valid: null },
          download: { state: 'downloading', downloaded_bytes: 1024, total_bytes: 4096 },
          in_use: false,
        },
      ],
      llama_runtime_available: true,
    })
    render(
      <ModelFields
        kind="embedding"
        fields={bindingFields('embedding', 'local', ['local'])}
        value={{ provider: 'local' }}
        onChange={vi.fn()}
      />,
    )
    expect(await screen.findByText('Built-in local models')).toBeTruthy()
    expect(screen.getByText('Cached · 2 KB')).toBeTruthy()
    expect(screen.getByText('Not downloaded yet')).toBeTruthy()
    expect(screen.getByText(/Downloading/)).toBeTruthy()
    expect(screen.getByText(/1 KB \/ 4 KB/)).toBeTruthy()
    expect(
      screen.getByText((_, element) => element?.textContent === 'In use'),
    ).toBeTruthy()
  })

  it('does not render the card for remote providers', async () => {
    translations = { 'models.fields.provider': 'Provider' }
    render(
      <ModelFields
        kind="embedding"
        fields={bindingFields('embedding', 'openai', ['openai'])}
        value={{ provider: 'openai' }}
        onChange={vi.fn()}
      />,
    )
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(screen.queryByText('Built-in local models')).toBeNull()
  })
})
