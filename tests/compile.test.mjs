import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { compile } from '../scripts/compile.mjs'

test('UI conversion uses the selected graph and never queues', async t => {
  const dir = await mkdtemp(join(tmpdir(),'aigate-offline-'))
  const input = join(dir,'ui.json'), output = join(dir,'api.json')
  const packet = {instanceId:'1177994494444830720', path:'场景/001.json',
    url:'https://demo.region1.waas.aigate.cc/', sha256:'example',
    workflow:{ nodes:[{id:7,type:'Example'}] }}
  t.after(async () => { delete globalThis.window; await rm(dir,{recursive:true}) })
  await writeFile(input, JSON.stringify(packet))
  const app = {
    graph:{_nodes:[]},
    loadGraphData(data) { this.graph._nodes=data.nodes },
    graphToPrompt(graph) {
      assert.deepEqual(graph._nodes,packet.workflow.nodes)
      return {output:{7:{class_type:'Example',inputs:{}}}}
    }
  }
  globalThis.window={app}
  const page = {
    goto(url) { assert.equal(url,packet.url) }, url() {return packet.url},
    waitForFunction(fn) {assert.ok(fn())}, evaluate(fn,arg) {return fn(arg)}
  }
  await compile(page,input,output)
  const data = JSON.parse(await readFile(output,'utf8'))
  assert.equal(data.instanceId,packet.instanceId)
  assert.equal(data.prompt[7].class_type,'Example')
  app.loadGraphData = () => false
  await assert.rejects(compile(page,input,output),/未载入/)
  page.url = () => 'https://example.invalid/'
  await assert.rejects(compile(page,input,output),/跳转/)
})
