#!/usr/bin/env node
/**
 * clawock-dsh package contract: the packed tarball, installed on its own,
 * must actually load.
 *
 * Run: node tests/dsh_plugin_package_contract.mjs
 * CI:  ci.yml runs it when plugin files change.
 *
 * Why this gate exists (2026-08-17): #708 added `zod` as a runtime dependency
 * of the generated typert host reflection. Every existing check stayed green —
 * the plugin spec imports lib/ modules straight out of the repo checkout,
 * where the repo's own node_modules happens to satisfy everything — and dsh
 * then crash-looped 83 times in production because the deployed plugin
 * directory had no zod. The class of failure the old gates could not see was
 * "declared dependency that nothing installs".
 *
 * So this test refuses to look at the checkout. It packs the package the way
 * npm would publish it, installs that tarball into an empty directory with
 * only its declared production dependencies, and imports every export entry.
 * A dependency that is imported but not declared fails here.
 */
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync, readdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import assert from 'node:assert/strict'

const HERE = fileURLToPath(new URL('.', import.meta.url))
const PLUGIN = resolve(HERE, '..', 'examples', 'dsh', 'packages', 'clawock-dsh')

const run = (cmd, args, cwd) =>
  execFileSync(cmd, args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })

test('packed clawock-dsh installs standalone and every export entry imports', async (t) => {
  const pkg = JSON.parse(readFileSync(join(PLUGIN, 'package.json'), 'utf8'))
  const work = mkdtempSync(join(tmpdir(), 'clawock-dsh-pkg-'))
  try {
    // 1. Pack exactly what would be published.
    const packed = run('npm', ['pack', '--pack-destination', work, '--silent'], PLUGIN).trim().split('\n').pop()
    const tarball = join(work, packed)
    assert.ok(existsSync(tarball), `npm pack produced ${packed}`)

    // 2. Install it into an empty project — nothing from the repo checkout is
    //    reachable from here, which is the whole point.
    const proj = join(work, 'proj')
    run('mkdir', ['-p', proj])
    writeFileSync(join(proj, 'package.json'), JSON.stringify({ name: 'contract', private: true, type: 'module' }))
    run('npm', ['install', '--omit=dev', '--no-audit', '--no-fund', '--silent', tarball], proj)

    const installed = join(proj, 'node_modules', 'clawock-dsh')
    assert.ok(existsSync(installed), 'clawock-dsh installed into the empty project')

    // 3. The package must ship the skill body — rc.6 skill discovery reads it
    //    from the installed package, so a missing file is a silent no-op.
    assert.ok(
      existsSync(join(installed, 'skills', 'investment-decision', 'SKILL.md')),
      'the published package ships skills/investment-decision/SKILL.md',
    )

    // 4. Import every export entry. This is what dsh's typert-loader does, and
    //    it is where a declared-but-uninstalled (or undeclared) dependency dies.
    const entries = Object.entries(pkg.exports || {})
      .filter(([name, spec]) => name !== './package.json' && spec && spec.default)
    assert.ok(entries.length >= 3, 'the package exposes its host/client/remote entries')
    for (const [name, spec] of entries) {
      const file = join(installed, spec.default)
      assert.ok(existsSync(file), `${name} -> ${spec.default} exists in the tarball`)
      // The browser bundle is a window.__ModuleLoader__ closure, not an ES
      // module — importing it outside a DOM proves nothing and throws. Its
      // registration is covered by decision_studio_plugin.spec.js instead.
      if (name === './client') continue
      await t.test(`import ${name}`, async () => {
        await import(pathToFileURL(file).href)
      })
    }

    await t.test('packed dsh gateway answers list in an empty workspace', () => {
      run(process.execPath, ['--input-type=module', '-e', `
        import assert from 'node:assert/strict'
        import { Context } from '@deepseek-ai/cordis'
        import { ClawockStudioGateway } from 'clawock-dsh'
        process.env.CLAWOCK_WORKSPACE = process.cwd()
        const gateway = new ClawockStudioGateway(new Context())
        assert.deepEqual(gateway.list(), { runs: [] })
      `], proj)
    })

    // 5. The OpenClaw entry (`/dispatch-list` and `/dispatch-stats`, package.json
    //    `openclaw.extensions`) loads from the installed package with its manifest beside it,
    //    and registers both commands. OpenClaw imports it in the gateway process, where none
    //    of dsh's modules exist.
    await t.test('OpenClaw entry registers /dispatch-list and /dispatch-stats', async () => {
      assert.deepEqual(pkg.openclaw?.extensions, ['./lib/chat.js'])
      const manifest = JSON.parse(readFileSync(join(installed, 'openclaw.plugin.json'), 'utf8'))
      for (const name of ['dispatch-list', 'dispatch-stats']) {
        assert.ok(manifest.commandAliases.some((alias) => alias.name === name), `${name} is in the manifest`)
      }
      const src = readFileSync(join(installed, 'lib', 'chat.js'), 'utf8')
      assert.ok(!/@deepseek-ai\//.test(src), 'the OpenClaw entry must not import dsh modules')
      const commands = []
      const mod = await import(pathToFileURL(join(installed, 'lib', 'chat.js')).href)
      mod.default({ registerCommand: (command) => { commands.push(command) } })
      assert.deepEqual(commands.map((command) => command.name), ['dispatch-list', 'dispatch-stats'])
      assert.equal(commands.find((command) => command.name === 'dispatch-stats').acceptsArgs, true,
        'the stats window is an argument')
    })

    // 6. Every runtime dependency the shipped code imports must be declared.
    //    (The import above would already fail, but this names the offender.)
    const declared = new Set([
      ...Object.keys(pkg.dependencies || {}),
      ...Object.keys(pkg.peerDependencies || {}),
    ])
    const libDir = join(installed, 'lib')
    const bare = new Set()
    for (const file of readdirSync(libDir).filter((f) => f.endsWith('.js'))) {
      const src = readFileSync(join(libDir, file), 'utf8')
      for (const m of src.matchAll(/\bfrom\s+["']([^."'][^"']*)["']/g)) {
        const id = m[1]
        if (id.startsWith('node:')) continue
        bare.add(id.startsWith('@') ? id.split('/').slice(0, 2).join('/') : id.split('/')[0])
      }
    }
    for (const id of bare) {
      assert.ok(declared.has(id), `lib/ imports "${id}" — it must be a declared dependency`)
    }
  } finally {
    rmSync(work, { recursive: true, force: true })
  }
})

/**
 * The npm page is this project's highest-traffic landing surface — more people
 * reach clawock-dsh through npm than through the repository — and until #790 it
 * was a dead end: `repository`, `homepage`, `bugs` and `author` were all absent
 * from the published metadata, so npm rendered no sidebar links at all, and the
 * README was Chinese-only with no link back to the live proof. A thousand
 * installs a month landed on a page with no exit.
 *
 * Two of these are load-bearing beyond presentation:
 *   - `repository` is what `npm publish --provenance` checks against the
 *     building repository; without it the release silently publishes unsigned.
 *   - relative image paths render as broken images on the npm page, because it
 *     is not served from the repository.
 */
test('the npm page keeps its links back to the repository and the live proof', () => {
  const pkg = JSON.parse(readFileSync(join(PLUGIN, 'package.json'), 'utf8'))

  assert.equal(pkg.repository?.type, 'git')
  assert.match(pkg.repository?.url ?? '', /github\.com\/KCNyu\/clawock/)
  assert.equal(pkg.repository?.directory, 'examples/dsh/packages/clawock-dsh')
  assert.match(pkg.homepage ?? '', /^https:\/\//)
  assert.match(pkg.bugs?.url ?? '', /github\.com\/KCNyu\/clawock\/issues/)
  assert.ok(pkg.author, 'package.json must name an author')

  const readme = readFileSync(join(PLUGIN, 'README.md'), 'utf8')
  for (const url of [
    'https://kcnyu.github.io/clawock/',
    'https://kcnyu.github.io/clawock/#reflect',
    'https://github.com/KCNyu/clawock',
  ]) {
    assert.ok(readme.includes(url), `README.md must link to ${url}`)
  }

  // The lead has to be readable by someone who does not read Chinese: the npm
  // audience is every DSH user, not only the ones who found the repo first.
  const lead = readme.split('\n---\n')[0]
  assert.ok(/[一-鿿]/.test(readme), 'the Chinese body must stay')
  assert.ok(!/[一-鿿]/.test(lead),
    'the section above the first --- must be the English lead, with no Chinese in it')

  // Repository images must be absolute raw.githubusercontent.com URLs (a
  // relative path breaks on the npm page); shields.io badge images are the
  // one other absolute host this file uses.
  for (const m of readme.matchAll(/!\[[^\]]*\]\(([^)]+)\)/g)) {
    assert.match(m[1],
      /^https:\/\/(raw\.githubusercontent\.com\/|img\.shields\.io\/)/,
      `README image ${m[1]} must be an absolute raw.githubusercontent.com (or shields.io badge) URL`)
  }
})

/**
 * #1586: #1480 added the Codex row with three config keys and never touched
 * the README, so its "可选配置" list quietly stopped being the list of what a
 * profile can set. The interface is the list; the README has to name each key.
 */
test('the README names every optional ClawockStudioConfig key', () => {
  const src = readFileSync(join(PLUGIN, 'src', 'desk.ts'), 'utf8')
  const body = src.match(/export interface ClawockStudioConfig \{([\s\S]*?)\n\}/)?.[1]
  assert.ok(body, 'ClawockStudioConfig not found in src/desk.ts')
  const keys = [...body.matchAll(/^\s*(\w+)\?:/gm)].map((m) => m[1])
  assert.ok(keys.length >= 10, `only ${keys.length} keys parsed from ClawockStudioConfig`)

  const readme = readFileSync(join(PLUGIN, 'README.md'), 'utf8')
  const missing = keys.filter((key) => !readme.includes('`' + key + '`'))
  assert.deepEqual(missing, [], `README.md 可选配置 is missing ${missing.join(', ')}`)
})

/**
 * #1990: the shipped cordis.patch.yml is the other copy of that list (README
 * points profile authors at it) and was in no gate: #1951 added
 * taskQueueOpsPath — the key that decides whether the chip can write at all —
 * and #1895 moved the slot counts to MAX_RUNNING_<AGENT>, and neither touched
 * the file. Same shape as the README gate: the interface is the list.
 */
test('cordis.patch.yml names every optional ClawockStudioConfig key', () => {
  const src = readFileSync(join(PLUGIN, 'src', 'desk.ts'), 'utf8')
  const body = src.match(/export interface ClawockStudioConfig \{([\s\S]*?)\n\}/)?.[1]
  assert.ok(body, 'ClawockStudioConfig not found in src/desk.ts')
  const keys = [...body.matchAll(/^\s*(\w+)\?:/gm)].map((m) => m[1])
  assert.ok(keys.length >= 10, `only ${keys.length} keys parsed from ClawockStudioConfig`)

  const patch = readFileSync(join(PLUGIN, 'cordis.patch.yml'), 'utf8')
  const listed = new Set([...patch.matchAll(/^\s*#\s+(\w+):/gm)].map((m) => m[1]))
  const missing = keys.filter((key) => !listed.has(key))
  assert.deepEqual(missing, [], `cordis.patch.yml's config block is missing ${missing.join(', ')}`)
  assert.ok(!/MAX_RUNNING for the slot count/.test(patch),
    'dispatchLimitsPath still documents the single slot count replaced by MAX_RUNNING_<AGENT>')
})

/**
 * #1587: the shipped skill's decision-contract.md says "See
 * `assets/decision.example.json`" and "Copy `assets/outcome.example.json`" —
 * the start of the evaluate flow — but the plugin's skill only carried
 * order.example.json, so an agent following the doc hit a missing file. The
 * pack under src/clawock/workflows/packs/ had them; nothing checked the copy.
 * Every skill-relative path a shipped skill document cites must be shipped,
 * and a file that mirrors the pack must still match it.
 */
test('every assets/ and references/ path the shipped skill cites exists', () => {
  const skill = join(PLUGIN, 'skills', 'investment-decision')
  const pack = resolve(HERE, '..', 'src', 'clawock', 'workflows', 'packs', 'investment-decision')
  const docs = ['SKILL.md', ...readdirSync(join(skill, 'references')).map((f) => join('references', f))]
    .filter((f) => f.endsWith('.md'))
  const cited = new Set()
  for (const doc of docs) {
    for (const m of readFileSync(join(skill, doc), 'utf8').matchAll(/`((?:assets|references)\/[\w.-]+)`/g)) {
      cited.add(m[1])
    }
  }
  assert.ok(cited.has('assets/outcome.example.json'), `citation scan found only ${[...cited]}`)
  const missing = [...cited].filter((path) => !existsSync(join(skill, path)))
  assert.deepEqual(missing, [], `shipped skill cites files it does not ship: ${missing.join(', ')}`)

  for (const path of cited) {
    if (!existsSync(join(pack, path))) continue
    assert.equal(readFileSync(join(skill, path), 'utf8'), readFileSync(join(pack, path), 'utf8'),
      `${path} in the plugin skill has drifted from the workflow pack's copy`)
  }
})
