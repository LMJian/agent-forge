import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { apply, inject } from '../../harness-devflow/dsh/index.js'

const root = fileURLToPath(new URL('../../harness-devflow', import.meta.url))
const skills = join(root, 'skills')

test('DeepSeek Harness registers every shipped skill and its entry point', () => {
  const registered = new Map()
  const warnings = []
  assert.deepEqual(inject, ['skills'])
  apply({
    skills: {
      register(skill) {
        assert(!registered.has(skill.name), `Duplicate skill registration: ${skill.name}`)
        registered.set(skill.name, skill)
      },
    },
    logger: { warn(message) { warnings.push(message) } },
  })

  const declared = readdirSync(skills, { withFileTypes: true })
    .filter(entry => entry.isDirectory())
    .map(entry => entry.name)
  assert.deepEqual(warnings, [])
  assert.deepEqual([...registered.keys()].sort(), [...declared, 'harness-devflow'].sort())
  for (const name of declared) {
    const skill = registered.get(name)
    const path = join(skills, name)
    const source = readFileSync(join(path, 'SKILL.md'), 'utf8')
    assert.equal(skill.path, join(path, 'SKILL.md'))
    assert.deepEqual(skill.resourceBase, { kind: 'directory', path })
    assert(skill.description.trim(), `Missing description: ${name}`)
    assert(skill.content.trim() && source.includes(skill.content.trim()), `Invalid content: ${name}`)
  }
  const entry = registered.get('harness-devflow')
  assert.deepEqual(entry.resourceBase, { kind: 'directory', path: root })
  assert.deepEqual(entry.invocation, { modelInvocable: true, userInvocable: true })
  for (const skill of registered.values()) {
    const depth = skill === entry ? '.' : '../..'
    const directory = join(skill.resourceBase.path, depth)
    assert(existsSync(join(directory, 'scripts/harness.py')), skill.name)
    assert(existsSync(join(directory, 'references/dsh-host.md')), skill.name)
  }
  assert(entry.content.includes('scripts/harness.py'))
  const version = JSON.parse(readFileSync(join(root, 'dsh/package.json'), 'utf8')).version
  const script = join(entry.resourceBase.path, 'scripts/harness.py')
  const actual = execFileSync('python3', ['-B', '-S', script, '--version'], { encoding: 'utf8' })
  assert.equal(actual.trim(), version, 'DSH must reach the packaged runtime without user dependencies')
})
