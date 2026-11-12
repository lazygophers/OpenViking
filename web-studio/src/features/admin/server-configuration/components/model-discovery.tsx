import type {
  LocalModelStatus,
  ModelConfig,
} from '#/features/admin/server-configuration/lib/config-file-api'
import { createConfigFileApi } from '#/features/admin/server-configuration/lib/config-file-api'
import { useAppConnection } from '#/features/connection/hooks/use-app-connection'
import { Badge } from '#/shared/ui/badge'
import { Button } from '#/shared/ui/button'
import {
  ArrowDownIcon,
  CheckIcon,
  Loader2Icon,
  RefreshCwIcon,
  XIcon,
} from 'lucide-react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

// Providers whose api_base speaks the OpenAI-compatible /models listing.
const LIST_MODEL_PROVIDERS = ['openai', 'litellm']

export function supportsModelListing(provider: string | undefined): boolean {
  return (
    typeof provider === 'string' &&
    LIST_MODEL_PROVIDERS.includes(provider.toLowerCase())
  )
}

function formatBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number') return ''
  const units = ['B', 'KB', 'MB', 'GB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
    value = Math.round(value * 10) / 10
  }
  return `${value} ${units[unit]}`
}

// "Read available models": fetch the provider's /models list so the user can
// pick a model id instead of typing one. Read-only; never shows the api_key.
export function FetchAvailableModels({
  kind,
  config,
  fallback,
  disabled,
  onPick,
}: {
  kind: 'vlm' | 'embedding'
  config: ModelConfig
  fallback: ModelConfig
  disabled: boolean
  onPick: (model: string) => void
}) {
  const { t } = useTranslation('settings')
  const { connection, serverMode } = useAppConnection()
  const [models, setModels] = React.useState<string[] | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [loading, setLoading] = React.useState(false)
  const active = React.useRef<AbortController | null>(null)
  React.useEffect(
    () => () => {
      active.current?.abort()
      active.current = null
    },
    [],
  )
  async function fetchModels() {
    if (loading || disabled) return
    const controller = new AbortController()
    active.current = controller
    setLoading(true)
    setError(null)
    try {
      const api = createConfigFileApi(connection, serverMode === 'trusted')
      const result = await api.availableModels(
        { kind, config, fallback },
        controller.signal,
      )
      if (active.current !== controller) return
      if (result.ok && result.models?.length) setModels(result.models)
      else if (result.ok) setError(t('models.fetchModels.empty'))
      else setError(`${t('models.fetchModels.failed')} (${result.code})`)
    } catch {
      if (active.current === controller)
        setError(`${t('models.fetchModels.failed')}`)
    } finally {
      if (active.current === controller) {
        setLoading(false)
        active.current = null
      }
    }
  }
  return (
    <div className="grid gap-2">
      <div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled || loading}
          onClick={() => void fetchModels()}
        >
          {loading ? (
            <Loader2Icon className="animate-spin" />
          ) : (
            <RefreshCwIcon />
          )}
          {t(
            loading
              ? 'models.fetchModels.fetching'
              : 'models.fetchModels.action',
          )}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-destructive text-xs">
          {error}
        </p>
      )}
      {models && (
        <div className="flex flex-wrap gap-2">
          {models.map((model) => (
            <Button
              key={model}
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setModels(null)
                onPick(model)
              }}
            >
              {model}
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}

// Built-in local model card: spec, cache state, live download progress.
export function LocalModelStatusCard({ disabled }: { disabled: boolean }) {
  const { t } = useTranslation('settings')
  const { connection, serverMode } = useAppConnection()
  const [models, setModels] = React.useState<LocalModelStatus[] | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [loading, setLoading] = React.useState(false)
  const load = React.useCallback(
    async (signal?: AbortSignal) => {
      if (!signal?.aborted) setLoading(true)
      setError(null)
      try {
        const api = createConfigFileApi(connection, serverMode === 'trusted')
        const result = await api.localModels(signal)
        if (!signal?.aborted) setModels(result.models)
      } catch {
        if (!signal?.aborted) setError(t('models.localModels.error'))
      } finally {
        if (!signal?.aborted) setLoading(false)
      }
    },
    [connection, serverMode, t],
  )
  React.useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])
  if (error)
    return (
      <p role="alert" className="text-destructive text-xs">
        {error}
      </p>
    )
  if (!models) return null
  return (
    <div className="grid gap-3 border-t pt-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-muted-foreground text-xs">
          {t('models.localModels.title')}
        </p>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={disabled || loading}
          onClick={() => void load()}
          aria-label={t('models.localModels.refresh')}
        >
          <RefreshCwIcon />
        </Button>
      </div>
      {models.map((model) => (
        <div key={model.model_name} className="grid gap-1 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="break-all font-mono">{model.model_name}</span>
            {model.in_use && (
              <Badge variant="outline">{t('models.localModels.inUse')}</Badge>
            )}
            {model.cache.exists ? (
              model.cache.sha256_valid === false ? (
                <Badge
                  variant="outline"
                  className="border-amber-500/40 text-amber-700 dark:text-amber-300"
                >
                  {t('models.localModels.checksumFailed')}
                </Badge>
              ) : (
                <Badge
                  variant="outline"
                  className="border-emerald-500/40 text-emerald-700 dark:text-emerald-400"
                >
                  <CheckIcon />
                  {t('models.localModels.cached')}
                  {model.cache.size_bytes
                    ? ` · ${formatBytes(model.cache.size_bytes)}`
                    : ''}
                </Badge>
              )
            ) : (
              <Badge
                variant="outline"
                className="border-amber-500/40 text-amber-700 dark:text-amber-300"
              >
                <ArrowDownIcon />
                {t('models.localModels.notCached')}
              </Badge>
            )}
            {model.download.state === 'downloading' && (
              <Badge variant="outline">
                <Loader2Icon className="animate-spin" />
                {t('models.localModels.downloading')}
                {typeof model.download.downloaded_bytes === 'number'
                  ? ` · ${formatBytes(model.download.downloaded_bytes)}${
                      model.download.total_bytes
                        ? ` / ${formatBytes(model.download.total_bytes)}`
                        : ''
                    }`
                  : ''}
              </Badge>
            )}
            {model.download.state === 'failed' && (
              <Badge
                variant="outline"
                className="border-destructive/40 text-destructive"
              >
                <XIcon />
                {t('models.localModels.downloadFailed')}
              </Badge>
            )}
          </div>
          {model.dimension ? (
            <p className="text-muted-foreground">
              {t('models.localModels.dimension', { dimension: model.dimension })}
            </p>
          ) : null}
        </div>
      ))}
    </div>
  )
}
