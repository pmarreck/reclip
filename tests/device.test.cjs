const { test } = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const vm = require('node:vm')

function setup(overrides={}) {
  const replies = []
  let request,dispose
  const adapter = vm.runInNewContext(
    readFileSync('static/device.js','utf8')+'\nconnect',
    {AbortController,AbortSignal,URL,addEventListener:(_,fn)=>{ dispose=fn },...overrides})
  adapter({
    device:{subscribe:fn=>{request=fn}, unsubscribe:fn=>{assert.equal(fn,request);request=null}},
    events:{send:msg=>replies.push(msg)}
  })
  return {replies,dispose,run:data=>request({card:3,key:'speakers',serial:14,...data})}
}

test('Firefox fallback restores focus and reports the actual operation', async ()=>{
  const field = {style:{},select(){this.selected=true},remove(){this.removed=true}}
  const previous = {focus(){this.focused=true}}
  const session = setup({window:{isSecureContext:true},navigator:{clipboard:{writeText:async()=>{throw Error('denied')}}},
    document:{activeElement:previous,createElement:()=>field,body:{append(){}},execCommand:cmd=>cmd==='copy'&&field.selected}})
  await session.run({tag:'copy',text:'Mira'})
  assert.equal(field.value,'Mira')
  assert.ok(previous.focused && field.removed)
  assert.deepEqual({...session.replies[0]},{card:3,key:'speakers',serial:14,tag:'copy',ok:true})
})

test('asynchronous clipboard denial never returns success',async()=>{
  const session = setup({navigator:{},document:{createElement(){throw Error('denied')}}})
  await session.run({tag:'copy',text:'message'})
  assert.equal(session.replies[0].ok,false)
})

test('speech replies preserve request identity and reject malformed server data', async ()=>{
  const results = [{job_id:'queued'}, {job_id:42}]
  const session = setup({fetch:async path=>{
    assert.equal(path,'/api/speak')
    return Response.json(results.shift())
  }})
  for (const serial of [3,4]) await session.run({tag:'listen',serial,body:{url:'https://fixture.invalid',source:'diarized'}})
  assert.equal(session.replies[0].job_id,'queued')
  assert.equal(session.replies[1].ok,false)
  assert.deepEqual(session.replies.map(m=>m.serial),[3,4])
})

test('only native speech downloads may reach the server',async()=>{
  let requests=0
  const session = setup({fetch:async()=>{requests++;return Response.json({})}})
  await session.run({tag:'save',body:{url:'https://fixture.invalid',source:'summary',format:'mp3'}})
  assert.equal(requests,0)
  assert.equal(session.replies[0].ok,false)
})

test('disposal aborts pending speech and suppresses late replies',async()=>{
  let complete,signal
  const session = setup({fetch:(_,options)=>{signal=options.signal;return new Promise(resolve=>{complete=resolve})}})
  const request=session.run({tag:'listen',body:{url:'https://fixture.invalid',source:'summary'}})
  session.dispose({persisted:false})
  assert.equal(signal.aborted,true)
  complete(Response.json({job_id:'late'}))
  await request
  assert.deepEqual(session.replies,[])
})
