import type { TFunction } from 'i18next'
import type { ModelConfig } from '#/features/admin/server-configuration/lib/config-file-api'
import { object } from '#/features/admin/server-configuration/lib/config-file-api'
import { LocalModelStatusCard } from '#/features/admin/server-configuration/components/model-discovery'
import { PLAIN_INPUT_PROPS } from '#/shared/lib/form-input'
import { Badge } from '#/shared/ui/badge'
import { Button } from '#/shared/ui/button'
import { Field, FieldLabel } from '#/shared/ui/field'
import { Input } from '#/shared/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '#/shared/ui/select'
import { Switch } from '#/shared/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '#/shared/ui/tabs'
import { Textarea } from '#/shared/ui/textarea'
import { ChevronDownIcon } from 'lucide-react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

export type ConfigSchema = Record<string, any>
const MASK = '********'
const MODEL_TAB_KINDS = ['vlm', 'embedding']
// Sections whose local provider gets the built-in model status card.
const LOCAL_MODEL_SECTIONS = ['rerank', 'query_planner']
// Backend JSON Schema flags. `x-restart-required` marks ov.conf fields that only
// apply after a server restart; `x-deprecated` marks retired fields that the form
// keeps visible with a badge instead of hiding.
const RESTART_REQUIRED = 'x-restart-required'
const DEPRECATED_FLAG = 'x-deprecated'

function resolveNode(schema: ConfigSchema, node: ConfigSchema): ConfigSchema {
  if (typeof node.$ref === 'string' && schema.$defs)
    // Keep the outer node so a description placed beside the $ref survives.
    return {
      ...node,
      ...resolveNode(
        schema,
        schema.$defs[String(node.$ref.split('/').pop())] ?? {},
      ),
    }
  if (Array.isArray(node.allOf) && node.allOf.length === 1)
    return { ...node, ...resolveNode(schema, node.allOf[0]) }
  if (Array.isArray(node.anyOf)) {
    const parts = node.anyOf
      .filter((part: ConfigSchema) => part.type !== 'null')
      .map((part: ConfigSchema) => resolveNode(schema, part))
    if (!parts.length) return node
    // A union of Literal branches is one enum; other unions keep their first branch.
    const merged =
      parts.length > 1 &&
      parts.every((part: ConfigSchema) => Array.isArray(part.enum))
        ? { enum: parts.flatMap((part: ConfigSchema) => part.enum) }
        : parts[0]
    return parts.length < node.anyOf.length
      ? { ...node, ...merged, nullable: true }
      : { ...node, ...merged }
  }
  // Literal emits `const`; `Optional` may emit a type array such as ["boolean", "null"].
  let leaf = node
  if ('const' in leaf && !Array.isArray(leaf.enum))
    leaf = { ...leaf, enum: [leaf.const] }
  if (Array.isArray(leaf.type)) {
    const types = leaf.type.filter((type: unknown) => type !== 'null')
    if (types.length === 1)
      leaf = {
        ...leaf,
        type: types[0],
        nullable: types.length < leaf.type.length,
      }
  }
  return leaf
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
    : Array.isArray(node.allOf) && node.allOf.length === 1
      ? node.allOf[0]
      : undefined
  return union ? refChain(schema, union) : []
}

// Retired ov.conf fields carry JSON Schema `deprecated: true`, the backend's
// structured `x-deprecated` flag, or a description opening with "Deprecated" /
// "[Deprecated" or tagging "(Deprecated"; prose that only mentions a deprecated
// field elsewhere does not match. Deprecated fields stay visible with a badge
// instead of being hidden: users must be able to see what their legacy keys mean.
const DEPRECATED = /^\s*\[?deprecated\b|\(deprecated\b/i
function isDeprecated(node: ConfigSchema): boolean {
  return (
    node.deprecated === true ||
    node[DEPRECATED_FLAG] === true ||
    (typeof node.description === 'string' && DEPRECATED.test(node.description))
  )
}

// Parser sections whose parser never reads the shared ParserConfig base fields
// (max_content_length / encoding / max_section_chars / section_size_flexibility).
// Display-layer hide only: hidden fields stay in the stored value via the spread
// in mergeSection, so saving never drops them. Field-consumption evidence:
// media parsers read only their own fields (openviking/parse/parsers/media/*.py),
// the code repo path reads only code.github_domains / github_raw_domain
// (openviking/parse/parsers/code/code.py), feishu reads only its API fields
// (openviking/parse/accessors/feishu_accessor.py), webfeed merges only
// cfg.<own fields> (openviking/parse/accessors/web_feed_accessor.py); the base
// fields are consumed only by the markdown/text parsers (markdown.py:446,669-671,
// base_parser.py:86). max_section_size is deprecated everywhere already.
const SECTION_HIDDEN_FIELDS: Record<string, string[]> = {
  image: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
  audio: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
  video: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
  code: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
  feishu: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
  webfeed: [
    'max_content_length',
    'encoding',
    'section_size_flexibility',
    'max_section_chars',
  ],
}

// Properties the form renders. Hidden fields stay in the stored value: callers spread
// the current object before applying an edit, so saving never drops them.
function visibleProperties(
  prop: ConfigSchema,
  section: string,
): Array<[string, ConfigSchema]> {
  const hidden = SECTION_HIDDEN_FIELDS[section] ?? []
  return Object.entries(
    (prop.properties ?? {}) as Record<string, ConfigSchema>,
  ).filter(([key]) => !hidden.includes(key))
}

type FieldProps = {
  id: string
  name: string
  // Schema path from the section root, mirroring the `settings:schemaDescriptions.*`
  // locale keys; untranslated descriptions fall back to the raw backend text.
  path: string[]
  node: ConfigSchema
  value: unknown
  stored: unknown
  disabled: boolean
  schema: ConfigSchema
  onChange: (value: unknown) => void
  // $ref names resolved by ancestors on the current render path; a repeat marks a cyclic schema.
  seen?: string[]
  // Scalar sections already title the section; the field label stays for screen readers only.
  labelHidden?: boolean
}

// ov.conf schema descriptions come from the backend in English; `settings.schemaDescriptions`
// carries per-section/field translations keyed by the same path, `_` marking a section's own
// description. Sections added later without a locale entry keep the raw description.
function schemaHelp(
  t: TFunction<'settings'>,
  path: string[],
  raw: unknown,
): string | undefined {
  if (typeof raw !== 'string') return undefined
  return t(`schemaDescriptions.${path.join('.')}`, { defaultValue: raw })
}

function Help({ text }: { text?: string }) {
  return text ? (
    <span className="text-xs text-muted-foreground">{text}</span>
  ) : null
}

// One hint line per field showing the schema default; an explicit null means
// "unset, the backend applies its built-in default at runtime". The {{value}}
// replace covers test doubles that skip i18next interpolation.
function defaultHint(
  t: TFunction<'settings'>,
  prop: ConfigSchema,
): string | undefined {
  if (!('default' in prop)) return undefined
  if (prop.default === null || prop.default === undefined)
    return t('models.schemaDefaultUnset')
  if (prop.format === 'password') return MASK
  const value =
    typeof prop.default === 'string'
      ? prop.default
      : JSON.stringify(prop.default)
  return String(t('models.schemaDefault', { value })).replace(
    '{{value}}',
    value,
  )
}

// The localized description is the primary label and the key is secondary system
// info. Its first sentence (or first line) titles the field; any remainder stays below
// as help. Abbreviations such as "e.g." do not end a sentence.
const FIRST_SENTENCE =
  /^.*?(?:[。！？]|(?<!\b(?:e\.g|i\.e|etc|vs))[.!?](?=\s|$))/
function splitHelp(text?: string): { title?: string; rest?: string } {
  if (!text) return {}
  const line = text.split('\n', 1)[0]
  const head = FIRST_SENTENCE.exec(line)?.[0] ?? line
  const title = head.trim()
  const rest = (title ? text.slice(head.length) : text).trim()
  return { title: title || undefined, rest: rest || undefined }
}

function KeyName({ name }: { name: string }) {
  return (
    <span className="font-mono text-xs font-normal text-muted-foreground">
      {name}
    </span>
  )
}

function RestartBadge({
  node,
  className,
}: {
  node: ConfigSchema
  className?: string
}) {
  const { t } = useTranslation('settings')
  return node[RESTART_REQUIRED] === true ? (
    <Badge variant="outline" className={className}>
      {t('models.schemaRestartRequired')}
    </Badge>
  ) : null
}

function DeprecatedBadge({ className }: { className?: string }) {
  const { t } = useTranslation('settings')
  return (
    <Badge variant="outline" className={className}>
      {t('models.schemaDeprecated')}
    </Badge>
  )
}

function FieldTitle({
  id,
  name,
  title,
  hidden,
  restart,
  deprecated,
}: {
  id: string
  name: string
  title?: string
  hidden?: boolean
  // Schema node whose restart flag adds a badge beside (not inside) the label.
  restart?: ConfigSchema
  // Schema node whose deprecation adds a badge beside the label.
  deprecated?: ConfigSchema
}) {
  const label = (
    <FieldLabel htmlFor={id} className={hidden ? 'sr-only' : undefined}>
      {title ?? name}
      {/* The space keeps the accessible name "<description> <key>". */}
      {title ? (
        <>
          {' '}
          <KeyName name={name} />
        </>
      ) : null}
    </FieldLabel>
  )
  const badges =
    !hidden && (restart?.[RESTART_REQUIRED] === true || isDeprecated(deprecated ?? {})) ? (
      <div className="flex items-center gap-2">
        {label}
        <RestartBadge node={restart ?? {}} />
        {isDeprecated(deprecated ?? {}) ? <DeprecatedBadge /> : null}
      </div>
    ) : null
  return badges ?? label
}

function SecretValue({
  id,
  name,
  stored,
  disabled,
  onChange,
  help,
  hint,
  labelHidden,
  restart,
  deprecated,
}: {
  id: string
  name: string
  stored: unknown
  disabled: boolean
  onChange: (value: unknown) => void
  help?: string
  hint?: string
  labelHidden?: boolean
  restart?: ConfigSchema
  deprecated?: ConfigSchema
}) {
  const { t } = useTranslation('settings')
  // Typed secrets live in local state; "" stays local so an untouched field keeps
  // the stored value instead of clearing it.
  const [draft, setDraft] = React.useState('')
  const { title, rest } = splitHelp(help)
  return (
    <Field className="gap-2">
      <FieldTitle
        id={id}
        name={name}
        title={title}
        hidden={labelHidden}
        restart={restart}
        deprecated={deprecated}
      />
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
      <Help text={help ? rest : t('models.secretKeepHint')} />
      <Help text={hint} />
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
  hint,
  labelHidden,
  restart,
  deprecated,
}: {
  id: string
  name: string
  value: unknown
  disabled: boolean
  onChange: (value: unknown) => void
  help?: string
  hint?: string
  labelHidden?: boolean
  restart?: ConfigSchema
  deprecated?: ConfigSchema
}) {
  const { t } = useTranslation('settings')
  const [text, setText] = React.useState(
    value === undefined || value === null ? '' : JSON.stringify(value, null, 2),
  )
  const { title, rest } = splitHelp(help)
  return (
    <Field className="gap-2">
      <FieldTitle
        id={id}
        name={name}
        title={title}
        hidden={labelHidden}
        restart={restart}
        deprecated={deprecated}
      />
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
      <Help text={rest} />
      <Help text={hint} />
    </Field>
  )
}

// Free-form fields with suggestion values (`x-enum-editable`): a text input
// with an optional suggestion list, so custom values (dotted vectordb backends,
// less common providers) keep working.
function EditableEnumField({
  id,
  name,
  title,
  rest,
  hint,
  prop,
  value,
  disabled,
  onChange,
  labelHidden,
}: {
  id: string
  name: string
  title?: string
  rest?: string
  hint?: string
  prop: ConfigSchema
  value: unknown
  disabled: boolean
  onChange: (value: unknown) => void
  labelHidden?: boolean
}) {
  const { t } = useTranslation('settings')
  const [open, setOpen] = React.useState(false)
  return (
    <Field className="gap-2">
      <FieldTitle
        id={id}
        name={name}
        title={title}
        hidden={labelHidden}
        restart={prop}
        deprecated={prop}
      />
      <div className="relative w-72">
        <Input
          id={id}
          type="text"
          {...PLAIN_INPUT_PROPS}
          disabled={disabled}
          value={value === undefined || value === null ? '' : String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="absolute top-1 right-1"
          disabled={disabled}
          aria-label={`${t('models.schemaSuggestions')} ${name}`}
          aria-expanded={open}
          aria-haspopup="listbox"
          onClick={() => setOpen((current) => !current)}
        >
          <ChevronDownIcon />
        </Button>
        {open && (
          <ul
            role="listbox"
            aria-label={name}
            className="absolute top-full z-10 mt-1 max-h-64 w-full overflow-y-auto rounded-md border bg-popover p-1 shadow-md"
          >
            {prop.enum.map((item: unknown) => (
              <li key={String(item)}>
                <button
                  type="button"
                  role="option"
                  aria-selected={value === item}
                  className="flex w-full items-center rounded px-2 py-1.5 text-left text-sm hover:bg-accent"
                  onClick={() => {
                    onChange(item)
                    setOpen(false)
                  }}
                >
                  {String(item)}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <Help text={rest} />
      <Help text={hint} />
    </Field>
  )
}

function SchemaField({
  id,
  name,
  path,
  node,
  value,
  stored,
  disabled,
  schema,
  onChange,
  seen = [],
  labelHidden,
}: FieldProps) {
  const { t } = useTranslation('settings')
  const chain = refChain(schema, node)
  // Cyclic $ref on the render path: degrade to the JSON editor instead of recursing forever.
  const prop = chain.some((ref) => seen.includes(ref))
    ? { description: node.description }
    : resolveNode(schema, node)
  const isObject = prop.type === 'object' && prop.properties
  // Nested objects keep their own description under `_`, like sections.
  const help = schemaHelp(t, isObject ? [...path, '_'] : path, prop.description)
  const { title, rest } = splitHelp(help)
  const hint = defaultHint(t, prop)
  if (isObject) {
    const current = object(value)
    return (
      <fieldset className="grid gap-4 rounded-md border p-4">
        <legend className="flex items-center gap-2 px-1 text-sm font-medium">
          {title ?? <span className="font-mono">{name}</span>}
          {title ? <KeyName name={name} /> : null}
          <RestartBadge node={prop} />
          {isDeprecated(prop) ? <DeprecatedBadge /> : null}
        </legend>
        <Help text={rest} />
        {visibleProperties(prop, path[0]).map(([key, child]) => (
          <SchemaField
            key={key}
            id={`${id}-${key}`}
            name={key}
            path={[...path, key]}
            node={child}
            value={current[key]}
            stored={object(stored)[key]}
            disabled={disabled}
            schema={schema}
            seen={[...seen, ...chain]}
            onChange={(next) => onChange({ ...current, [key]: next })}
          />
        ))}
      </fieldset>
    )
  }
  // The backend marks fields by key name (e.g. `forward_api_key`); only strings hold secrets.
  if (
    prop.format === 'password' &&
    prop.type !== 'boolean' &&
    !Array.isArray(prop.enum)
  )
    return (
      <SecretValue
        id={id}
        name={name}
        stored={stored}
        disabled={disabled}
        onChange={onChange}
        help={help}
        hint={hint}
        labelHidden={labelHidden}
        restart={prop}
        deprecated={prop}
      />
    )
  if (Array.isArray(prop.enum) && prop['x-enum-editable'] === true)
    return (
      <EditableEnumField
        id={id}
        name={name}
        title={title}
        rest={rest}
        hint={hint}
        prop={prop}
        value={value}
        disabled={disabled}
        onChange={onChange}
        labelHidden={labelHidden}
      />
    )
  if (Array.isArray(prop.enum)) {
    // Items keep the schema's own values so integer Literals save as numbers; the
    // null item lets Optional enums clear back to the default.
    const items: Array<{ value: unknown; label: string }> = [
      ...(prop.nullable
        ? [{ value: null, label: t('models.schemaUnset') }]
        : []),
      ...prop.enum.map((item: unknown) => ({
        value: item,
        label: String(item),
      })),
    ]
    return (
      <Field className="gap-2">
        <FieldTitle
          id={id}
          name={name}
          title={title}
          hidden={labelHidden}
          restart={prop}
          deprecated={prop}
        />
        <Select
          items={items}
          disabled={disabled}
          value={prop.enum.includes(value) ? value : null}
          onValueChange={(next) => onChange(next)}
        >
          <SelectTrigger id={id} className="w-72">
            <SelectValue placeholder={t('models.schemaUnset')} />
          </SelectTrigger>
          <SelectContent>
            {items.map((item) => (
              <SelectItem key={item.label} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Help text={rest} />
        <Help text={hint} />
      </Field>
    )
  }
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
          <FieldTitle
            id={id}
            name={name}
            title={title}
            hidden={labelHidden}
            restart={prop}
            deprecated={prop}
          />
          {/* Optional booleans: an unset value reads as off; clearing restores the default. */}
          {prop.nullable && typeof value === 'boolean' ? (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={disabled}
              aria-label={`${t('models.schemaUnset')} ${name}`}
              onClick={() => onChange(null)}
            >
              {t('models.schemaUnset')}
            </Button>
          ) : null}
        </div>
        <Help text={rest} />
        <Help text={hint} />
      </Field>
    )
  if (prop.type === 'integer' || prop.type === 'number')
    return (
      <Field className="gap-2">
        <FieldTitle
          id={id}
          name={name}
          title={title}
          hidden={labelHidden}
          restart={prop}
          deprecated={prop}
        />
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
        <Help text={rest} />
        <Help text={hint} />
      </Field>
    )
  if (prop.type === 'string')
    return (
      <Field className="gap-2">
        <FieldTitle
          id={id}
          name={name}
          title={title}
          hidden={labelHidden}
          restart={prop}
          deprecated={prop}
        />
        <Input
          id={id}
          type="text"
          {...PLAIN_INPUT_PROPS}
          disabled={disabled}
          value={value === undefined || value === null ? '' : String(value)}
          onChange={(event) => onChange(event.target.value)}
        />
        <Help text={rest} />
        <Help text={hint} />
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
      labelHidden={labelHidden}
      restart={prop}
      deprecated={prop}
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
  const { t } = useTranslation('settings')
  // Object sections store their description under `_`; scalar sections use the
  // section name itself, matching the locale tree.
  const help = schemaHelp(
    t,
    prop.properties ? [name, '_'] : [name],
    prop.description,
  )
  const fields = visibleProperties(prop, name)
  const { title, rest } = splitHelp(help)
  return (
    <details
      className="min-w-0 border-b pb-4 last:border-b-0"
      open={Boolean(edit)}
    >
      <summary className="w-fit cursor-pointer text-sm font-medium hover:underline">
        {title ?? <span className="font-mono">{name}</span>}
        {title ? (
          <span className="ml-2">
            <KeyName name={name} />
          </span>
        ) : null}
        <RestartBadge node={prop} className="ml-2" />
        {isDeprecated(prop) ? <DeprecatedBadge className="ml-2" /> : null}
      </summary>
      <div className="mt-4 grid gap-4">
        {/* Scalar sections show the remainder on their single field instead. */}
        {fields.length ? <Help text={rest} /> : null}
        {fields.length ? (
          fields.map(([key, child]) => (
            <SchemaField
              key={key}
              id={`schema-${name}-${key}`}
              name={key}
              path={[name, key]}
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
            path={[name]}
            node={node}
            value={value}
            stored={stored}
            disabled={disabled}
            schema={schema}
            seen={chain}
            labelHidden
            // Scalar sections store scalar edits; keep them as-is.
            onChange={(next) => onChange(next as ModelConfig)}
          />
        )}
        {/* Local rerank / query_planner show the same built-in model card as embedding. */}
        {LOCAL_MODEL_SECTIONS.includes(name) &&
        !disabled &&
        String(object(value).provider ?? '').toLowerCase() === 'local' ? (
          <LocalModelStatusCard disabled={false} />
        ) : null}
      </div>
    </details>
  )
}

// ov.conf schema sections grouped into tabs for the form editor. Tab labels are
// `settings.models.schemaTab<Id>` locales; any section missing from this list
// falls back to the last tab so new backend sections never disappear.
export const SCHEMA_TABS: ReadonlyArray<{
  id: string
  sections: ReadonlyArray<string>
}> = [
  {
    id: 'General',
    sections: [
      'default_account',
      'default_user',
      'default_agent',
      'service_name',
      'server',
      'runtime_config',
      'gateway',
      'enable_watch_scheduler',
      'watch_leader_provider',
      'reconcile_system_assets_on_startup',
      'log',
      'queue_workers',
      'allow_private_networks',
      'default_search_mode',
      'default_search_limit',
      'language_fallback',
      'output_language_override',
      'auto_generate_l0',
      'auto_generate_l1',
    ],
  },
  {
    id: 'Retrieval',
    sections: [
      'query_planner',
      'rerank',
      'rules',
      'retrieval',
      'grep',
      'glob',
      'memory',
      'semantic',
    ],
  },
  {
    id: 'Parsing',
    sections: [
      'parser',
      'anydoc',
      'audio',
      'code',
      'directory',
      'feishu',
      'html',
      'image',
      'markdown',
      'pdf',
      'text',
      'video',
      'webfeed',
    ],
  },
  {
    id: 'Storage',
    sections: [
      'cache',
      'storage',
      'encryption',
      'git',
      'expiry',
      'reindex',
      'ttl',
    ],
  },
  {
    id: 'Advanced',
    sections: [
      'oauth',
      'ingest',
      'telemetry',
      'prompts',
      'parser_api',
      'compile_api',
      'connector',
      'agent_evolution',
    ],
  },
]

type SectionTabsProps = {
  sections: Array<[string, ConfigSchema]>
  raw: Record<string, unknown>
  edits: Record<string, unknown>
  disabled: boolean
  schema: ConfigSchema
  onChange: (section: string, value: unknown) => void
}

function SchemaSectionTabs({
  sections,
  raw,
  edits,
  disabled,
  schema,
  onChange,
}: SectionTabsProps) {
  const { t } = useTranslation('settings')
  const [active, setActive] = React.useState<string>()
  const byName = new Map(sections)
  const listed = new Set(SCHEMA_TABS.flatMap((tab) => [...tab.sections]))
  const fallback = sections
    .map(([name]) => name)
    .filter((name) => !listed.has(name))
  // Tabs left without visible sections (e.g. all deprecated) are not shown.
  const tabs = SCHEMA_TABS.map((tab, index) => ({
    id: tab.id,
    names: [
      ...tab.sections.filter((name) => byName.has(name)),
      ...(index === SCHEMA_TABS.length - 1 ? fallback : []),
    ],
  })).filter((tab) => tab.names.length)
  return (
    <Tabs
      value={active ?? tabs[0]?.id}
      onValueChange={setActive}
      className="min-w-0 gap-4"
    >
      <TabsList variant="line" aria-label={t('models.schemaTabs')}>
        {tabs.map((tab) => (
          <TabsTrigger key={tab.id} value={tab.id}>
            {t(`models.schemaTab${tab.id}`)}
          </TabsTrigger>
        ))}
      </TabsList>
      {tabs.map(({ id, names }) => {
        return (
          <TabsContent key={id} value={id} className="grid min-w-0 gap-4">
            {names.map((name) => (
              <SchemaSection
                key={name}
                name={name}
                node={byName.get(name) as ConfigSchema}
                raw={raw}
                edit={edits[name]}
                disabled={disabled}
                schema={schema}
                onChange={(value) => onChange(name, value)}
              />
            ))}
          </TabsContent>
        )
      })}
    </Tabs>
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
    <SchemaSectionTabs
      sections={sections}
      raw={raw}
      edits={edits}
      disabled={disabled}
      schema={schema}
      onChange={onChange}
    />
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
