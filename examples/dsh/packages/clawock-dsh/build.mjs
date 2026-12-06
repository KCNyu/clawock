/**
 * clawock-dsh build — three official passes over the real source tree.
 *
 *   1. host pass   `tsdown.host.config.mjs` + `@deepseek-ai/dsh-typert-generator`
 *                  → lib/{index,scan,ledger,freshness}.js and the generated
 *                    reflection lib/typert.{host,client}.* + the client Remote
 *                    contribution lib/typert.remote-client.*
 *   2. client pass `tsdown.client.config.mjs` → lib/client.js (browser bundle,
 *                  CSS Modules inlined), wrapped as a module-loader closure
 *   3. declarations `tsc -p tsconfig.declarations.json` → lib/types
 *
 * The generator discovers packages from the workspace root's
 * tsconfig.host.json / tsconfig.client.json and only accepts project
 * references under `<root>/packages/` — which is exactly this repository's
 * `examples/dsh` layout, so the passes run in place. Until #731 this build
 * fabricated that layout in a temporary directory and copied `src/` into it;
 * the generator then analyzed the copy, and nothing tied the committed `lib/`
 * to the real sources.
 *
 * Generated `lib/` artifacts are committed — CI and DSH consume them without a
 * build step — and `ci.yml` rebuilds them on every plugin PR
 * and fails on any diff, so "does lib/ match src/?" is a machine-checked
 * question.
 */

import { execFile } from 'node:child_process'
import { readFile, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { promisify } from 'node:util'

const exec = promisify(execFile)
const pkg = process.cwd()
const node = process.execPath
const tsdown = join(pkg, 'node_modules/tsdown/dist/run.mjs')
const tsc = join(pkg, 'node_modules/typescript/bin/tsc')

const run = (args) => exec(node, [tsdown, ...args, '--tsconfig', 'tsconfig.bundle.json', '--no-report'], { cwd: pkg })

/**
 * Wrap the browser bundle as the `window.__ModuleLoader__.load({...})` closure
 * DSH's client loader evaluates, resolving externals through its `require`.
 * @param file - the emitted lib/client.js, rewritten in place.
 */
async function wrapWebClient(file) {
  let source = (await readFile(file, 'utf8')).replace(/[ \t]+$/gm, '')
  // The bundler stamps each `//#region` with the module's path *as resolved on
  // this machine*, so an inlined dependency would otherwise make the committed
  // artifact a function of the checkout directory rather than of the source.
  source = source.replace(
    /^(\/\/#(?:end)?region )(.*?)(node_modules\/.*)$/gm,
    (_, tag, _absolute, rest) => `${tag}${rest}`,
  )
  const match = source.match(/export \{ ([^}]+) \};\n?$/)
  if (!match) throw new Error('client bundle must end with named exports')
  const exports = match[1]
  let body = source.slice(0, match.index)
  body = body.replace(/^import \{ ([^}]+) \} from ["']([^"']+)["'];?$/gm, (_, names, id) => `const { ${names} } = require("${id}");`)
  body = body.replace(/^import \* as ([A-Za-z_$][\w$]*) from ["']([^"']+)["'];?$/gm, (_, name, id) => `const ${name} = require("${id}");`)
  body = body.replace(/^import ([A-Za-z_$][\w$]*) from ["']([^"']+)["'];?$/gm, (_, name, id) => `const ${name} = require("${id}").default ?? require("${id}");`)
  body = body.replace(/^import ["']([^"']+)["'];?$/gm, (_, id) => `require("${id}");`)
  if (/^\s*(?:import|export)\b/m.test(body)) throw new Error('client bundle must be self-contained')
  await writeFile(file, `window.__ModuleLoader__.load({
  id: "clawock-dsh",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
${body}
    Object.assign(exports, { ${exports} });
    return module.exports;
  }
});
`)
}

// Bootstrap for a lib-less checkout: the client half imports the generated
// Remote contribution through the package's own `./remote` export, which pass
// 1 emits but pass 1 also has to type-check that import. A placeholder here is
// overwritten by the generator moments later; an existing artifact is left
// alone so the pass sees the real descriptors.
const remoteArtifact = join(pkg, 'lib/typert.remote-client.js')
if (!existsSync(remoteArtifact)) {
  await writeFile(remoteArtifact, "export const TYPERT_REMOTE = { package: 'clawock-dsh', descriptors: [] }\n")
  await writeFile(join(pkg, 'lib/typert.remote-client.d.ts'),
    "export declare const TYPERT_REMOTE: import('@deepseek-ai/dsh-typert-protocol').TypertRemoteContribution\n")
}

await run(['--config', 'tsdown.host.config.mjs'])
await patchTypertAlignment()
await patchTypertSide()
await patchTypertReconstructed()
await patchTypertPositionOpen()
await patchTypertTraceReadability()
await patchTypertBalance()
await patchTypertTaskQueue()
await patchTypertQueueAction()
await patchTypertWorkbenchAction()
await patchTypertTaskStats()
await patchTypertVerdictKind()
await patchTypertCodecFactories()
await run(['--config', 'tsdown.client.config.mjs'])
await exec(node, [tsc, '-p', 'tsconfig.declarations.json', '--pretty', 'false'], { cwd: pkg })
await wrapWebClient(join(pkg, 'lib/client.js'))

/**
 * DSH 0.1.7's Typert loader requires a lazy create() factory on every strict
 * codec. Our pinned generator still emits eager schema fields, including in
 * the hand-maintained Remote methods above. Convert both faces before the
 * client pass inlines the Remote contribution. Keep the rewrite idempotent so
 * a future generator that emits create() needs no special path.
 */
async function patchTypertCodecFactories() {
  for (const rel of ['lib/typert.host.js', 'lib/typert.remote-client.js']) {
    const file = join(pkg, rel)
    const source = await readFile(file, 'utf8')
    const old = source.match(/^\s+schema: [A-Za-z_$][\w$]*,$/gm) ?? []
    const updated = source.replace(/^(\s+)schema: ([A-Za-z_$][\w$]*),$/gm,
      (_, indent, name) => `${indent}create: () => ${name},`)
    const factories = updated.match(/^\s+create: \(\) => [A-Za-z_$][\w$]*,$/gm) ?? []
    if (factories.length < 9 || updated.includes('schema: ')) {
      throw new Error(`patchTypertCodecFactories: unexpected codec layout in ${rel} (${old.length} converted)`)
    }
    if (updated !== source) await writeFile(file, updated)
  }
}

/**
 * Same discipline as the alignment patch: the clawock checkout cannot
 * regenerate the Typert host face, so the committed artifacts carry the
 * balance wire fields by hand. Re-assert after every build, idempotently;
 * a missing anchor throws instead of silently shipping a box the wire
 * cannot carry.
 */
async function patchTypertBalance() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const invocationMarker = `id: 'clawock-dsh#clawockStudio/balance',`
  const schemaAnchor = 'const clawock_dsh_clawockStudio_get_parameter_0$schema = z.string()'
  const invocationAnchor = `    {
      id: 'clawock-dsh#clawockStudio/get',`
  const balanceSchemas = `const clawock_dsh_clawockStudio_balance_parameter_0$schema = z.boolean()
const clawock_dsh_clawockStudio_balance_result$schema = z.object({
  'providers': z.array(z.object({
  'provider': z.string(),
  'label': z.string(),
  'result': z.object({
  'configured': z.boolean(),
  'snapshot': z.union([z.literal(null), z.object({
  'isAvailable': z.boolean(),
  'unit': z.string(),
  'currency': z.string(),
  'totalBalance': z.string(),
  'grantedBalance': z.string(),
  'toppedUpBalance': z.string(),
  'asOf': z.string(),
  'note': z.string(),
  'windows': z.array(z.object({
  'label': z.string(),
  'percent': z.union([z.number(), z.literal(null)]),
  'resetAt': z.string(),
  'durationMins': z.union([z.number(), z.literal(null)]),
  'resetAtMs': z.union([z.number(), z.literal(null)]),
})),
})]),
  'status': z.union([z.literal("fresh"), z.literal("cached"), z.literal("stale"), z.literal("failed"), z.literal("no-key")]),
  'low': z.boolean(),
  'message': z.union([z.literal(null), z.string()]),
  'threshold': z.number(),
  'refreshMs': z.number(),
}),
})),
  'refreshMs': z.number(),
})
`
  const balanceInvocation = `    {
      id: 'clawock-dsh#clawockStudio/balance',
      service: 'clawockStudio',
      namespace: 'clawockStudio',
      method: 'balance',
      invocation: { kind: 'direct' },
      parameters: [
        {
          name: 'force',
          wire: 'force',
          source: 'json',
          codec: {
            mode: 'strict',
            typeSymbol: 'clawock-dsh#clawockStudio/balance:force',
            schema: clawock_dsh_clawockStudio_balance_parameter_0$schema,
          },
        },
      ],
      result: {
        mode: 'strict',
        typeSymbol: 'clawock-dsh/types#BalancesResult',
        schema: clawock_dsh_clawockStudio_balance_result$schema,
      },
      sourceLocation: {"file":"packages/clawock-dsh/src/index.ts","line":121,"column":3},
    },
`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(invocationMarker)) continue
    if (!source.includes(schemaAnchor) || !source.includes(invocationAnchor)) {
      throw new Error(`patchTypertBalance: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(schemaAnchor, `${balanceSchemas}${schemaAnchor}`)
    source = source.replace(invocationAnchor, `${balanceInvocation}${invocationAnchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +clawockStudio.balance`)
  }
}


/**
 * The task-queue chip's Remote method, hand-carried for the same reason as
 * balance above. The client bundle inlines typert.remote-client.js as
 * committed, so a change here needs two builds before lib/client.js carries
 * it (CI builds once from the committed, already-patched artifact).
 */
async function patchTypertTaskQueue() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const invocationMarker = `id: 'clawock-dsh#clawockStudio/taskQueue',`
  const schemaAnchor = 'const clawock_dsh_clawockStudio_get_parameter_0$schema = z.string()'
  const invocationAnchor = `    {
      id: 'clawock-dsh#clawockStudio/get',`
  const schemasHead = 'const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = z.boolean()'
  const schemas = `const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = z.boolean()
const clawock_dsh_clawockStudio_taskQueue_task$schema = z.object({
  'id': z.string(),
  'name': z.string(),
  'agent': z.string(),
  'model': z.string(),
  'state': z.string(),
  'waiting': z.string(),
  'slot': z.string(),
  'attempts': z.number(),
  'stalls': z.number().optional(),
  'outcome': z.string(),
  'startedAtMs': z.union([z.number(), z.literal(null)]),
  'updatedAtMs': z.union([z.number(), z.literal(null)]),
  'wakeAtMs': z.union([z.number(), z.literal(null)]),
  'patrol': z.boolean(),
  'summary': z.string(),
  'lastEvent': z.string(),
  'lastEventAtMs': z.union([z.number(), z.literal(null)]),
  'needs': z.string().optional(),
  'needsAck': z.boolean().optional(),
  'stage': z.string().optional(),
  'attention': z.string().optional(),
  'finishedAtMs': z.union([z.number(), z.literal(null)]).optional(),
  'question': z.boolean().optional(),
  'questionRecommend': z.number().optional(),
  'queuedAtMs': z.union([z.number(), z.literal(null)]).optional(),
  'waitMs': z.union([z.number(), z.literal(null)]).optional(),
  'position': z.union([z.number(), z.literal(null)]).optional(),
  'priority': z.number().optional(),
  'protected': z.boolean().optional(),
  'modelRequested': z.string().optional(),
  'modelUsed': z.string().optional(),
  'effortRequested': z.string().optional(),
  'effortUsed': z.string().optional(),
  'notify': z.array(z.string()).optional(),
  'notified': z.array(z.string()).optional(),
  'notifyFailed': z.array(z.string()).optional(),
  'notifyAtMs': z.union([z.number(), z.literal(null)]).optional(),
  'runnerApi': z.number().optional(),
  'session': z.string().optional(),
  'cancelling': z.boolean().optional(),
  'deadlineAtMs': z.union([z.number(), z.literal(null)]).optional(),
  'maxAttempts': z.union([z.number(), z.literal(null)]).optional(),
  'quotaResumes': z.union([z.number(), z.literal(null)]).optional(),
  'quotaResumesUsed': z.union([z.number(), z.literal(null)]).optional(),
  'tokensIn': z.union([z.number(), z.literal(null)]).optional(),
  'tokensCacheW': z.union([z.number(), z.literal(null)]).optional(),
  'tokensCacheR': z.union([z.number(), z.literal(null)]).optional(),
  'tokensOut': z.union([z.number(), z.literal(null)]).optional(),
  'tokensTotal': z.union([z.number(), z.literal(null)]).optional(),
  'costUsd': z.string().optional(),
})
const clawock_dsh_clawockStudio_taskQueue_result$schema = z.object({
  'available': z.boolean(),
  'status': z.union([z.literal("fresh"), z.literal("cached"), z.literal("stale"), z.literal("failed")]),
  'message': z.union([z.literal(null), z.string()]),
  'asOf': z.string(),
  'refreshMs': z.number(),
  'maxRunning': z.number(),
  'slotLimits': z.array(z.object({
  'agent': z.string(),
  'max': z.number(),
})).optional(),
  'opencodePool': z.array(z.string()).optional(),
  'running': z.number(),
  'active': z.array(clawock_dsh_clawockStudio_taskQueue_task$schema),
  'recent': z.array(clawock_dsh_clawockStudio_taskQueue_task$schema),
  'pending': z.array(clawock_dsh_clawockStudio_taskQueue_task$schema).optional(),
  'pendingTotal': z.number().optional(),
  'patrol': z.object({
  'service': z.string(),
  'phase': z.union([z.literal("running"), z.literal("yielding"), z.literal("waiting"), z.literal("stopped"), z.literal("unknown")]),
  'round': z.string(),
  'detail': z.string(),
  'untilMs': z.union([z.number(), z.literal(null)]),
  'progress': z.object({
    'records': z.union([z.number(), z.literal(null)]),
    'lensInventory': z.boolean(),
    'areaInventory': z.boolean(),
    'firstAt': z.string(),
    'rejected': z.number(),
    'issuesAt': z.string(),
    'lenses': z.array(z.object({
      'name': z.string(),
      'rounds': z.union([z.number(), z.literal(null)]),
      'open': z.union([z.number(), z.literal(null)]),
      'last': z.union([z.literal(null), z.object({
        'endedAt': z.string(), 'round': z.string(), 'axis': z.string(),
        'result': z.string(), 'seconds': z.union([z.number(), z.literal(null)]),
      })]),
    })),
    'areas': z.array(z.object({ 'name': z.string(), 'open': z.union([z.number(), z.literal(null)]) })),
  }).optional(),
  'rounds': z.array(z.object({
  'endedAt': z.string(),
  'round': z.string(),
  'axis': z.string(),
  'result': z.string(),
  'seconds': z.union([z.number(), z.literal(null)]),
})),
}),
  'queues': z.array(z.object({
  'agent': z.string(),
  'held': z.boolean(),
  'holder': z.string(),
  'holderNote': z.string().optional(),
  'order': z.array(z.string()),
  'quotaUntilMs': z.union([z.number(), z.literal(null)]),
  'quotaBy': z.string(),
})).optional(),
  'ops': z.object({
  'available': z.boolean(),
  'version': z.string(),
  'repoVersion': z.string(),
  'api': z.number(),
  'runnerApi': z.number(),
  'fairWaitSec': z.number(),
  'error': z.string(),
}).optional(),
  'statsApi': z.boolean().optional(),
  'logDir': z.string().optional(),
})
`
  const invocation = `    {
      id: 'clawock-dsh#clawockStudio/taskQueue',
      service: 'clawockStudio',
      namespace: 'clawockStudio',
      method: 'taskQueue',
      invocation: { kind: 'direct' },
      parameters: [
        {
          name: 'force',
          wire: 'force',
          source: 'json',
          codec: {
            mode: 'strict',
            typeSymbol: 'clawock-dsh#clawockStudio/taskQueue:force',
            schema: clawock_dsh_clawockStudio_taskQueue_parameter_0$schema,
          },
        },
      ],
      result: {
        mode: 'strict',
        typeSymbol: 'clawock-dsh/types#TaskQueueResult',
        schema: clawock_dsh_clawockStudio_taskQueue_result$schema,
      },
      sourceLocation: {"file":"packages/clawock-dsh/src/index.ts","line":254,"column":3},
    },
`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(invocationMarker)) {
      // Already carried: refresh the schema block (it sits right before the
      // anchor) so a field added to DispatchTask reaches the wire too —
      // otherwise zod strips it and the client never sees it.
      const start = source.indexOf(schemasHead)
      const end = source.indexOf(schemaAnchor)
      if (start < 0 || end < start) throw new Error(`patchTypertTaskQueue: schema block not found in ${rel}`)
      if (source.slice(start, end) === schemas) continue
      await writeFile(file, source.slice(0, start) + schemas + source.slice(end))
      console.log(`patched ${rel}: refreshed clawockStudio.taskQueue schemas`)
      continue
    }
    if (!source.includes(schemaAnchor) || !source.includes(invocationAnchor)) {
      throw new Error(`patchTypertTaskQueue: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(schemaAnchor, `${schemas}${schemaAnchor}`)
    source = source.replace(invocationAnchor, `${invocation}${invocationAnchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +clawockStudio.taskQueue`)
  }
}


/**
 * The stats layer's read door: three typed parameters and the TaskStats shape.
 * Hand-carried like queueAction because the generation environment here cannot
 * re-emit the Remote face (see the note at the bottom of this file). Inserted
 * before the taskQueue block, which patchTypertTaskQueue rewrites.
 */
async function patchTypertTaskStats() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const invocationMarker = `id: 'clawock-dsh#clawockStudio/taskStats',`
  const schemaAnchor = 'const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = z.boolean()'
  const invocationAnchor = `    {
      id: 'clawock-dsh#clawockStudio/get',`
  const schemas = `const clawock_dsh_clawockStudio_taskStats_parameter_0$schema = z.union([z.number(), z.literal(null)])
const clawock_dsh_clawockStudio_taskStats_parameter_1$schema = z.union([z.string(), z.literal(null)])
const clawock_dsh_clawockStudio_taskStats_parameter_2$schema = z.boolean()
const clawock_dsh_clawockStudio_taskStats_result$schema = z.object({
  'available': z.boolean(),
  'error': z.string(),
  'since': z.union([z.literal(null), z.string()]),
  'days': z.union([z.literal(null), z.number()]),
  'patrolIncluded': z.boolean(),
  'asOf': z.string(),
  'agents': z.array(z.object({
  'agent': z.string(),
  'tasks': z.number(),
  'live': z.number(),
  'states': z.array(z.object({
  'name': z.string(),
  'count': z.number(),
})),
  'outcomes': z.array(z.object({
  'name': z.string(),
  'count': z.number(),
})),
  'tokensTotal': z.number(),
  'tokensUnknown': z.number(),
  'costUsdEstimate': z.number(),
  'costUnpriced': z.number(),
  'costNoRun': z.number().optional(),
  'costFree': z.number(),
})),
  'daily': z.record(z.string(), z.record(z.string(), z.object({
  'tasks': z.number(),
  'tokens': z.number(),
  'unknown': z.number(),
}))).optional(),
})
`
  const param = (i, name) => `        {
          name: '${name}',
          wire: '${name}',
          source: 'json',
          codec: {
            mode: 'strict',
            typeSymbol: 'clawock-dsh#clawockStudio/taskStats:${name}',
            schema: clawock_dsh_clawockStudio_taskStats_parameter_${i}$schema,
          },
        },
`
  const invocation = `    {
      id: 'clawock-dsh#clawockStudio/taskStats',
      service: 'clawockStudio',
      namespace: 'clawockStudio',
      method: 'taskStats',
      invocation: { kind: 'direct' },
      parameters: [
${param(0, 'days')}${param(1, 'since')}${param(2, 'patrol')}      ],
      result: {
        mode: 'strict',
        typeSymbol: 'clawock-dsh/types#TaskStats',
        schema: clawock_dsh_clawockStudio_taskStats_result$schema,
      },
      sourceLocation: {"file":"packages/clawock-dsh/src/index.ts","line":166,"column":3},
    },
`
  const schemasHead = 'const clawock_dsh_clawockStudio_taskStats_parameter_0$schema = '
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(invocationMarker)) {
      const start = source.indexOf(schemasHead)
      const resStart = start >= 0 ? source.indexOf('const clawock_dsh_clawockStudio_taskStats_result$schema = ', start) : -1
      const nextConst = resStart >= 0 ? source.indexOf('\nconst ', resStart) : -1
      const end = nextConst >= 0 ? nextConst + 1 : -1
      if (start < 0 || end < start) throw new Error(`patchTypertTaskStats: schema block not found in ${rel}`)
      if (source.slice(start, end) === schemas) continue
      await writeFile(file, source.slice(0, start) + schemas + source.slice(end))
      console.log(`patched ${rel}: refreshed clawockStudio.taskStats schemas`)
      continue
    }
    if (!source.includes(schemaAnchor) || !source.includes(invocationAnchor)) {
      throw new Error(`patchTypertTaskStats: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(schemaAnchor, `${schemas}${schemaAnchor}`)
    source = source.replace(invocationAnchor, `${invocation}${invocationAnchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +clawockStudio.taskStats`)
  }
}


/**
 * The task chip's write door, hand-carried like taskQueue above. Three string
 * parameters; the answer is flat (the ops entry's full JSON rides in `detail`),
 * so later ops fields reach the client without another schema change.
 */
async function patchTypertQueueAction() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const invocationMarker = `id: 'clawock-dsh#clawockStudio/queueAction',`
  // Before the taskQueue block, not after it: patchTypertTaskQueue rewrites everything from its
  // own head to the get anchor, and would drop these schemas while the invocation stayed.
  const schemaAnchor = 'const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = z.boolean()'
  const invocationAnchor = `    {
      id: 'clawock-dsh#clawockStudio/get',`
  const schemas = `const clawock_dsh_clawockStudio_queueAction_parameter_0$schema = z.string()
const clawock_dsh_clawockStudio_queueAction_parameter_1$schema = z.string()
const clawock_dsh_clawockStudio_queueAction_parameter_2$schema = z.string()
const clawock_dsh_clawockStudio_queueAction_result$schema = z.object({
  'ok': z.boolean(),
  'code': z.number(),
  'action': z.string(),
  'id': z.string(),
  'message': z.string(),
  'detail': z.string(),
})
`
  const param = (i, name) => `        {
          name: '${name}',
          wire: '${name}',
          source: 'json',
          codec: {
            mode: 'strict',
            typeSymbol: 'clawock-dsh#clawockStudio/queueAction:${name}',
            schema: clawock_dsh_clawockStudio_queueAction_parameter_${i}$schema,
          },
        },
`
  const invocation = `    {
      id: 'clawock-dsh#clawockStudio/queueAction',
      service: 'clawockStudio',
      namespace: 'clawockStudio',
      method: 'queueAction',
      invocation: { kind: 'direct' },
      parameters: [
${param(0, 'action')}${param(1, 'id')}${param(2, 'arg')}      ],
      result: {
        mode: 'strict',
        typeSymbol: 'clawock-dsh/types#QueueActionResult',
        schema: clawock_dsh_clawockStudio_queueAction_result$schema,
      },
      sourceLocation: {"file":"packages/clawock-dsh/src/index.ts","line":281,"column":3},
    },
`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(invocationMarker)) continue
    if (!source.includes(schemaAnchor) || !source.includes(invocationAnchor)) {
      throw new Error(`patchTypertQueueAction: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(schemaAnchor, `${schemas}${schemaAnchor}`)
    source = source.replace(invocationAnchor, `${invocation}${invocationAnchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +clawockStudio.queueAction`)
  }
}


/**
 * The workbench presets' write door: two string parameters (action, task id)
 * and the same flat result as queueAction. Hand-carried for the same reason;
 * it calls the dispatcher entry, not the ops entry, so it is its own method.
 */
async function patchTypertWorkbenchAction() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const invocationMarker = `id: 'clawock-dsh#clawockStudio/workbenchAction',`
  const schemaAnchor = 'const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = z.boolean()'
  const invocationAnchor = `    {
      id: 'clawock-dsh#clawockStudio/get',`
  const schemas = `const clawock_dsh_clawockStudio_workbenchAction_parameter_0$schema = z.string()
const clawock_dsh_clawockStudio_workbenchAction_parameter_1$schema = z.string()
const clawock_dsh_clawockStudio_workbenchAction_result$schema = z.object({
  'ok': z.boolean(),
  'code': z.number(),
  'action': z.string(),
  'id': z.string(),
  'message': z.string(),
  'detail': z.string(),
})
`
  const param = (i, name) => `        {
          name: '${name}',
          wire: '${name}',
          source: 'json',
          codec: {
            mode: 'strict',
            typeSymbol: 'clawock-dsh#clawockStudio/workbenchAction:${name}',
            schema: clawock_dsh_clawockStudio_workbenchAction_parameter_${i}$schema,
          },
        },
`
  const invocation = `    {
      id: 'clawock-dsh#clawockStudio/workbenchAction',
      service: 'clawockStudio',
      namespace: 'clawockStudio',
      method: 'workbenchAction',
      invocation: { kind: 'direct' },
      parameters: [
${param(0, 'action')}${param(1, 'id')}      ],
      result: {
        mode: 'strict',
        typeSymbol: 'clawock-dsh/types#QueueActionResult',
        schema: clawock_dsh_clawockStudio_workbenchAction_result$schema,
      },
      sourceLocation: {"file":"packages/clawock-dsh/src/index.ts","line":281,"column":3},
    },
`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(invocationMarker)) continue
    if (!source.includes(schemaAnchor) || !source.includes(invocationAnchor)) {
      throw new Error(`patchTypertWorkbenchAction: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(schemaAnchor, `${schemas}${schemaAnchor}`)
    source = source.replace(invocationAnchor, `${invocation}${invocationAnchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +clawockStudio.workbenchAction`)
  }
}


/**
 * The T+1 verdict code, same hand-carried wire field as the balance schema
 * above. Without it zod strips `verdictKind` from every trace, the client
 * silently falls back to the host's rendered `verdict` text, and a non-Chinese
 * reader gets Chinese verdicts with nothing failing — the reason this is a
 * build step rather than a one-off edit.
 */
async function patchTypertVerdictKind() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const marker = `'verdictKind': z.union([z.literal("up")`
  const anchor = `  'verdict': z.string(),
  'tone': z.union([z.literal("win"), z.literal("loss"), z.literal("flat")]),`
  const patched = `  'verdictKind': z.union([z.literal("up"), z.literal("down"), z.literal("soldEarly"), z.literal("soldRight"), z.literal("flat")]),
  'verdict': z.string(),
  'tone': z.union([z.literal("win"), z.literal("loss"), z.literal("flat")]),`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(marker)) continue
    if (!source.includes(anchor)) {
      throw new Error(`patchTypertVerdictKind: anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(anchor, patched)
    await writeFile(file, source)
    console.log(`patched ${rel}: +t1.verdictKind`)
  }
}

console.log('built clawock-dsh/lib')

/**
 * The clawock checkout cannot regenerate the Typert host face: the generator
 * resolves `@Remote` symbols through `isTypeMetaSymbol`, which requires the
 * `@deepseek-ai/dsh-typert-protocol` declaration to be a *workspace* package —
 * true inside the official dsh repo, never here, where it lives in
 * node_modules. The committed `lib/typert.host.js` / `typert.remote-client.js`
 * are therefore a frozen snapshot from the dsh workspace; every wire field
 * added since (e.g. `TraceDecision.alignment`, 2026-08-17 #738) had silently
 * been missing from both the host encode schema and the client decode schema,
 * so the 与计划反向 chip could never render.
 *
 * Until the generator gains a node_modules fallback, this step re-applies the
 * known hand-maintained fields after every build. Idempotent and exact: a
 * field already present is left alone, and the inserted text is a byte-for-
 * byte constant, so the committed artifact stays reproducible and the CI
 * zero-diff gate keeps meaning something.
 */
async function patchTypertAlignment() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const marker = `  'alignment': z.union([z.literal("same"), z.literal("opposite"), z.literal("other"), z.literal(null)]),`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(marker)) continue
    // Insert INSIDE the TraceDecision object: between its last field
    // (`source`) and the closing `})]),` of the decision union — not after it,
    // which would land on the enclosing trade row instead.
    const head = `  'source': z.union([z.literal(null), z.string()]),\n`
    const tail = `})]),`
    if (!source.includes(head) || !source.includes(`${head}${tail}`)) {
      throw new Error(`patchTypertAlignment: decision-object anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(`${head}${tail}`, `${head}${marker}\n${tail}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +TraceDecision.alignment`)
  }
}

/**
 * Carry the reconstructed-opening-lot marker across the strict Typert codec.
 * The trace reader marks the nine pre-ledger opening lots and the client uses
 * the flag to withhold T+1 and the "no plan" line; without this key zod strips
 * it and every placeholder renders as a real fill (#3122, #3399).
 */
async function patchTypertReconstructed() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const marker = `  'reconstructed': z.literal(true).optional(),`
  const anchor = `  'holdPnl': z.union([z.literal(null), z.number()]),`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(marker)) continue
    if (!source.includes(anchor)) {
      throw new Error(`patchTypertReconstructed: trade-object anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(anchor, `${anchor}\n${marker}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +Trade.reconstructed`)
  }
}

/**
 * Preserve the host-computed trade direction across the strict Typert codec.
 * The client uses this field for the sell filter and its T+1 denominator; if
 * it is absent, zod strips it and every fill becomes sideless in the browser.
 */
async function patchTypertSide() {
  const files = ['lib/typert.host.js', 'lib/typert.remote-client.js']
  const marker = `  'side': z.union([z.literal("add"), z.literal("reduce"), z.literal(null)]),`
  const anchor = `  'holdPnl': z.union([z.literal(null), z.number()]),`
  for (const rel of files) {
    const file = join(pkg, rel)
    let source = await readFile(file, 'utf8')
    if (source.includes(marker)) continue
    if (!source.includes(anchor)) {
      throw new Error(`patchTypertSide: trade-object anchor missing in ${rel} — generator output changed?`)
    }
    source = source.replace(anchor, `${marker}\n${anchor}`)
    await writeFile(file, source)
    console.log(`patched ${rel}: +EnrichedTrade.side`)
  }
}

/** Carry the optional host-side position status through both wire codecs. */
async function patchTypertPositionOpen() {
  const marker = `  'positionOpen': z.boolean().optional(),`
  const anchor = `  'holdPnl': z.union([z.literal(null), z.number()]),`
  for (const rel of ['lib/typert.host.js', 'lib/typert.remote-client.js']) {
    const file = join(pkg, rel)
    const source = await readFile(file, 'utf8')
    if (source.includes(marker)) continue
    if (!source.includes(anchor)) throw new Error(`positionOpen schema anchor missing in ${rel}`)
    await writeFile(file, source.replace(anchor, `${anchor}\n${marker}`))
  }
}


/** Accept older trace payloads while keeping file readability on the wire. */
async function patchTypertTraceReadability() {
  const fields = {
    ledger: ['ledgerReadable'],
    traces: ['portfolioReadable', 'ledgerReadable'],
  }
  for (const rel of ['lib/typert.host.js', 'lib/typert.remote-client.js']) {
    const file = join(pkg, rel)
    const source = await readFile(file, 'utf8')
    let updated = source
    for (const [method, keys] of Object.entries(fields)) {
      const start = `const clawock_dsh_clawockStudio_${method}_result$schema = z.object({\n`
      const startIndex = updated.indexOf(start)
      const bodyStart = startIndex + start.length
      // The generator ends nested objects with additional closing tokens.
      const bodyEnd = updated.indexOf('\n})\n', bodyStart)
      if (startIndex < 0 || bodyEnd < 0) {
        throw new Error(`${method} readability schema missing in ${rel}`)
      }
      const lines = updated.slice(bodyStart, bodyEnd).split('\n')
        .filter(line => !keys.some(key => line.startsWith(`  '${key}':`)))
      lines.push(...keys.map(key => `  '${key}': z.boolean().optional(),`))
      updated = updated.slice(0, bodyStart) + lines.join('\n') + updated.slice(bodyEnd)
    }
    if (updated !== source) await writeFile(file, updated)
  }
}
