import type { ModelConfig } from '#/features/admin/server-configuration/lib/config-file-api'
import { object } from '#/features/admin/server-configuration/lib/config-file-api'
import { PLAIN_INPUT_PROPS } from '#/shared/lib/form-input'
import { Field, FieldLabel } from '#/shared/ui/field'
import { Input } from '#/shared/ui/input'
import {
  Select,
  SelectContent,
  SelectTrigger,
  SelectValue,
} from '#/shared/ui/select'
import { Switch } from '#/shared/ui/switch'
import { Textarea } from '#/shared/ui/textarea'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

export type ConfigSchema = Record<string, any>
const MASK = '********'
const MODEL_TAB_KINDS = ['vlm', 'embedding']

function resolveNode(schema: ConfigSchema, node: ConfigSchema): ConfigSchema {
  if (typeof node.$ref === 'string' && schema.$defs)
    return resolveNode(
      schema,
      schema.$defs[String(node.$ref.split('/').pop())] ?? {},
    )
  const union = Array.isArray(node.anyOf)
    ? node.anyOf.find((part: ConfigSchema) => part.type !== 'null')
    : undefined
  return union ? { ...node, ...resolveNode(schema, union) } : node
}

// $ref names a node resolves through ($ref / anyOf chains). A name repeating within
// one render path means the schema is cyclic; recursion must stop there.
function refChain(schema: ConfigSchema, node: ConfigSchema): string[] {
  if (typeof node.$ref === 'string' && schema.$defs) {
    const name = String(node.$ref.split('/').pop())
    return [name, ...refChain(schema, schema.$defs[name] ?? {})]
  }
  const union = Array.isArray(node.anyOf)
    ? node.anyOf.find((part: ConfigSchema) => part.type !== 'null')
    : undefined
  return union ? refChain(schema, union) : []
}

type FieldProps = {
  id: string
  name: string
  node: ConfigSchema
  value: unknown
  stored: unknown
  disabled: boolean
  schema: ConfigSchema
  onChange: (value: unknown) => void
  // $ref names resolved by ancestors on the current render path; a repeat marks a cyclic schema.
  seen?: string[]
}

function Help({ text }: { text?: string }) {
  return text ? (
    <span className="text-xs text-muted-foreground">{text}</span>
  ) : null
}

function SecretValue({
  id,
  name,
  stored,
  disabled,
  onChange,
  help,
}: {
  id: string
  name: string
  stored: unknown
  disabled: boolean
  onChange: (value: unknown) => void
  help?: string
}) {
  const { t } = useTranslation('settings')
  // Typed secrets live in local state; "" stays local so an untouched field keeps
  // the stored value instead of clearing it.
  const [draft, setDraft] = React.useState('')
  return (
    <Field className="gap-2">
      <FieldLabel htmlFor={id} className="text-xs">
        {name}
      </FieldLabel>
      <Input
        id={id}
        type="password"
        {...PLAIN_INPUT_PROPS}
        autoComplete="new-password"
        disabled={disabled}
        placeholder={stored ? MASK : undefined}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value)
          onChange(event.target.value === '' ? undefined : event.target.value)
        }}
      />
      <Help text={help ?? t('models.secretKeepHint')} />
    </Field>
  )
}

function JsonValue({
  id,
  name,
  value,
  disabled,
  onChange,
  help,
}: {
  id: string
  name: string
  value: unknown
  disabled: boolean
  onChange: (value: unknown) => void
  help?: string
}) {
  const { t } = useTranslation('settings')
  const [text, setText] = React.useState(
    value === undefined || value === null ? '' : JSON.stringify(value, null, 2),
  )
  return (
    <Field className="gap-2">
      <FieldLabel htmlFor={id} className="text-xs">
        {name}
      </FieldLabel>
      <Textarea
        id={id}
        rows={4}
        className="font-mono text-xs"
        disabled={disabled}
        value={text}
        onChange={(event) => {
          const input = event.currentTarget
          setText(input.value)
          try {
            const parsed = input.value.trim() ? JSON.parse(input.value) : null
            if (parsed !== null && typeof parsed !== 'object')
              throw new Error(t('models.invalidJsonObject'))
            input.setCustomValidity('')
            onChange(parsed)
          } catch {
            input.setCustomValidity(t('models.invalidJsonObject'))
          }
        }}
      />
      <Help text={help} />
    </Field>
  )
}

function SchemaField({
  id,
  name,
  node,
  value,
  stored,
  disabled,
  schema,
  onChange,
  seen = [],
}: FieldProps) {
  const { t } = useTranslation('settings')
  const chain = refChain(schema, node)
  // Cyclic $ref on the render path: degrade to the JSON editor instead of recursing forever.
  const prop = chain.some((ref) => seen.includes(ref))
    ? {}
    : resolveNode(schema, node)
  const help =
    typeof prop.description === 'string' ? prop.description : undefined
  if (prop.type === 'object' && prop.properties) {
    const current = object(value)
    return (
      <fieldset className="grid gap-4 rounded-md border p-4">
        <legend className="px-1 font-mono text-sm">{name}</legend>
        {Object.entries(prop.properties as Record<string, ConfigSchema>).map(
          ([key, child]) => (
            <SchemaField
              key={key}
              id={`${id}-${key}`}
              name={key}
              node={child}
              value={current[key]}
              stored={object(stored)[key]}
              disabled={disabled}
              schema={schema}
              seen={[...seen, ...chain]}
              onChange={(next) => onChange({ ...current, [key]: next })}
            />
          ),
        )}
      </fieldset>
    )
  }
  if (prop.format === 'password')
    return (
      <SecretValue
        id={id}
        name={name}
        stored={stored}
        disabled={disabled}
        onChange={onChange}
        help={help}
      />
    )
  if (Array.isArray(prop.enum))
    return (
      <Field className="gap-2">
        <FieldLabel htmlFor={id} className="text-xs">
          {name}
        </FieldLabel>
        <Select
          items={prop.enum.map((item: unknown) => ({
            value: String(item),
            label: String(item),
          }))}
          disabled={disabled}
          value={
            typeof value === 'string' || typeof value === 'number'
              ? String(value)
              : null
          }
          onValueChange={(next) => onChange(next)}
        >
          <SelectTrigger id={id} className="w-72">
            <SelectValue placeholder={t('models.schemaUnset')} />
          </SelectTrigger>
          <SelectContent />
        </Select>
        <Help text={help} />
      </Field>
    )
  if (prop.type === 'boolean')
    return (
      <Field className="gap-2">
        <div className="flex items-center gap-2">
          <Switch
            id={id}
            disabled={disabled}
            checked={value === true}
            onCheckedChange={(checked) => onChange(checked === true)}
          />
          <FieldLabel htmlFor={id} className="font-mono text-xs">
            {name}
          </FieldLabel>
        </div>
        <Help text={help} />
      </Field>
    )
  if (prop.type === 'integer' || prop.type === 'number')
    return (
      <Field className="gap-2">
        <FieldLabel htmlFor={id} className="text-xs">
          {name}
        </FieldLabel>
        <Input
          id={id}
          type="number"
          step={prop.type === 'integer' ? 1 : 'any'}
          {...PLAIN_INPUT_PROPS}
          disabled={disabled}
          value={value === undefined || value === null ? '' : String(value)}
          onChange={(event) =>
            onChange(
              event.target.value === ''
                ? undefined
                : Number(event.target.value),
            )
          }
        />
        <Help text={help} />
      </Field>
    )
  if (prop.type === 'string')
    return (
      <Field className="gap-2">
        <FieldLabel htmlFor={id} className="text-xs">
          {name}
        </FieldLabel>
        <Input
          id={id}
          type="text"
          {...PLAIN_INPUT_PROPS}
          disabled={disabled}
          value={value === undefined || value === null ? '' : String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
        <Help text={help} />
      </Field>
    )
  // Arrays, unions and free-form dicts fall back to a small JSON editor.
  return (
    <JsonValue
      id={id}
      name={name}
      value={value}
      disabled={disabled}
      onChange={onChange}
      help={help}
    />
  )
}

// Scalar section values (e.g. top-level `default_user: string`) pass through
// untouched; only object sections merge stored values with edits.
function mergeSection(raw: unknown, edit: unknown): unknown {
  if (edit === undefined) {
    return raw && typeof raw === 'object' && !Array.isArray(raw)
      ? { ...raw }
      : raw
  }
  const bothObjects =
    raw !== null &&
    edit !== null &&
    typeof raw === 'object' &&
    typeof edit === 'object' &&
    !Array.isArray(raw) &&
    !Array.isArray(edit)
  return bothObjects ? { ...raw, ...edit } : edit
}

function SchemaSection({
  name,
  node,
  raw,
  edit,
  disabled,
  schema,
  onChange,
}: {
  name: string
  node: ConfigSchema
  raw: Record<string, unknown>
  edit: unknown
  disabled: boolean
  schema: ConfigSchema
  onChange: (value: unknown) => void
}) {
  const value = mergeSection(raw[name], edit)
  const stored = object(raw[name])
  const prop = resolveNode(schema, node)
  const chain = refChain(schema, node)
  const help = typeof prop.description === 'string' ? prop.description : undefined
  const fields = Object.entries(
    (prop.properties ?? {}) as Record<string, ConfigSchema>,
  )
  return (
    <details
      className="min-w-0 border-b pb-4 last:border-b-0"
      open={Boolean(edit)}
    >
      <summary className="w-fit cursor-pointer font-mono text-sm font-medium hover:underline">
        {name}
        {help ? (
          <span className="ml-2 text-xs font-normal text-muted-foreground">
            {help}
          </span>
        ) : null}
      </summary>
      <div className="mt-4 grid gap-4">
        {fields.length ? (
          fields.map(([key, child]) => (
            <SchemaField
              key={key}
              id={`schema-${name}-${key}`}
              name={key}
              node={child}
              value={object(value)[key]}
              stored={stored[key]}
              disabled={disabled}
              schema={schema}
              seen={chain}
              onChange={(next) => onChange({ ...object(value), [key]: next })}
            />
          ))
        ) : (
          <SchemaField
            id={`schema-${name}`}
            name={name}
            node={node}
            value={value}
            stored={stored}
            disabled={disabled}
            schema={schema}
            seen={chain}
            // Scalar sections store scalar edits; keep them as-is.
            onChange={(next) => onChange(next as ModelConfig)}
          />
        )}
      </div>
    </details>
  )
}

export function SchemaSections({
  schema,
  content,
  edits,
  disabled,
  onChange,
}: {
  schema?: ConfigSchema
  content: string
  edits: Record<string, unknown>
  disabled: boolean
  onChange: (section: string, value: unknown) => void
}) {
  const raw = React.useMemo<Record<string, unknown>>(() => {
    try {
      const parsed: unknown = JSON.parse(content)
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>)
        : {}
    } catch {
      return {}
    }
  }, [content])
  if (!schema) return null
  const sections = Object.entries(
    object(schema.properties) as Record<string, ConfigSchema>,
  ).filter(([key]) => !MODEL_TAB_KINDS.includes(key))
  if (!sections.length) return null
  return (
    <div className="grid min-w-0 gap-4">
      {sections.map(([name, node]) => (
        <SchemaSection
          key={name}
          name={name}
          node={node}
          raw={raw}
          edit={edits[name]}
          disabled={disabled}
          schema={schema}
          onChange={(value) => onChange(name, value)}
        />
      ))}
    </div>
  )
}

/**
 * Drops untouched secret drafts (kept as `undefined`) so masked values keep the
 * stored secret; explicit nulls survive and clear a field.
 */
export function buildSettings(
  edits: Record<string, unknown>,
): Record<string, unknown> {
  const prune = (value: unknown): unknown =>
    value && typeof value === 'object' && !Array.isArray(value)
      ? Object.fromEntries(
          Object.entries(value)
            .filter(([, item]) => item !== undefined)
            .map(([key, item]) => [key, prune(item)]),
        )
      : value
  return Object.fromEntries(
    Object.entries(edits).map(([section, value]) => [section, prune(value)]),
  )
}
