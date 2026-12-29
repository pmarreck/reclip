// Check the actual optimized initializers and port directions. The source set
// here is deliberately small and uses only unit and JSON flags.
import { readFileSync, readdirSync } from 'node:fs'
import assert from 'node:assert/strict'

export async function checkPorts(browser) {
  const entries = new Map()
  const ports = new Map()
  for (const file of readdirSync('frontend/src').filter(name=>name.endsWith('.elm'))) {
    const source = readFileSync('frontend/src/'+file,'utf8')
    const name = file.slice(0,-4)
    if (/^main\s*:/m.test(source)) {
      const signature = source.match(/^main : Program (\(\)|D\.Value) /m)
      assert.ok(signature, 'Unsupported flags in '+file)
      entries.set(name,signature[1])
    }
    for (const line of source.split('\n').filter(s=>/^port (?!module\b)/.test(s))) {
      const outgoing = line.match(/^port (\w+) : (?:E\.Value|String) -> Cmd msg$/)
      const incoming = line.match(/^port (\w+) : \(D\.Value -> msg\) -> Sub msg$/)
      assert.ok(outgoing||incoming, 'Unsupported declaration '+line)
      const key = (outgoing||incoming)[1]
      assert.ok(!ports.has(key))
      ports.set(key,outgoing?'subscribe':'send')
    }
  }
  const examples = {
    Main:{flags:'fixture-version',ports:['device','events']},
    Landing:{flags:{query:'?demo=1',fragment:'#fetch'},ports:['redirect']},
    Tour:{flags:{episode:'Sample',title:'Test',slides:[],hash:''},ports:['present','locationChanged']}
  }
  assert.deepEqual([...entries.keys()].sort(),Object.keys(examples).sort())
  const page = await browser.newPage({offline:true,serviceWorkers:'block'})
  const errors = []
  page.on('pageerror',e=>errors.push(e.message))
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text())})
  await page.route('**/*',route=>route.fulfill(route.request().isNavigationRequest()
    ? {contentType:'text/html',body:'<main></main>'} : {json:{}}))
  for (const [name,flags] of entries) {
    const example=examples[name]
    assert.equal(flags==='()',!example.flags)
    await page.goto('https://fixture.invalid/')
    await page.addScriptTag({path:'web/'+name+'.js'})
    const result=await page.evaluate(({name,flags})=>{
      const node=document.querySelector('main')
      const {ports}=Elm[name].init({node,flags})
      return {names:Object.keys(Elm),ports:Object.fromEntries(Object.entries(ports)
        .map(([key,port])=>[key,Object.keys(port).sort()])),alert:!!document.querySelector('[role=alert]')}
    },{name,flags:example.flags})
    assert.deepEqual(result.names,[name])
    assert.deepEqual(Object.keys(result.ports).sort(),example.ports.sort())
    for (const [key,methods] of Object.entries(result.ports)) {
      assert.ok(ports.has(key))
      assert.deepEqual(methods,ports.get(key)==='send'?['send']:['subscribe','unsubscribe'])
      ports.delete(key)
    }
    if(name==='Tour') assert.ok(result.alert,'empty slides need an error')
  }
  assert.equal(ports.size,0)
  assert.deepEqual(errors,[])
  await page.close()
}
