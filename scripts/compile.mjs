// Run with an agent-owned, fresh Ego Lite page, in the current task space.
import { readFile, writeFile } from 'node:fs/promises'

export async function compile(page, input, output) {
  const { url, instanceId, path, sha256, workflow } = JSON.parse(await readFile(input, 'utf8'))
  const target = new URL(url)
  if (target.protocol !== 'https:' || !target.hostname.endsWith('.aigate.cc') ||
      target.username || target.password || target.search || target.hash ||
      !Array.isArray(workflow?.nodes)) throw Error('无效的实例页面或编辑器工作流')
  await page.goto(target.href)
  const actual = new URL(await page.url())
  if (actual.origin !== target.origin || actual.pathname !== target.pathname)
    throw Error('实例页面跳转，请检查权限和路径')
  await page.waitForFunction(() => Boolean(window.app?.graph && window.app?.graphToPrompt),
    undefined, { timeout: 90000 })
  const prompt = await page.evaluate(async (data) => {
    const app = window.app
    const ids = data.nodes.map(n => String(n.id))
    const loaded = await app.loadGraphData(data, true, false, null,
      { showMissingNodesDialog: false, showMissingModelsDialog: false })
    if (loaded === false) throw Error('工作流未载入')
    const graph = app.rootGraph || app.graph
    const nodes = graph._nodes || graph.nodes
    if (!nodes || ids.length !== nodes.length ||
        !ids.every(id => nodes.some(n => String(n.id) === id)) ||
        nodes.some(n => n.has_errors || n.type === 'MissingNode'))
      throw Error('缺少节点或载入内容不匹配')
    const { output } = await app.graphToPrompt(graph)
    if (!output || !Object.keys(output).length) throw Error('未得到 API 图')
    return output
  }, workflow)
  await writeFile(output, JSON.stringify({instanceId, path, sha256, prompt}),
    { flag: 'wx', mode: 0o600 })
  console.log({ instanceId, path, nodes: Object.keys(prompt).length })
}
