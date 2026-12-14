import test from 'node:test';
import assert from 'node:assert/strict';
import { apiRequest } from '../src/apiRequest.mjs';

const response = (body, ok=true, status=200) => ({ok,status,headers:{get:()=> 'request-id'},json:async()=>body});
test('successful translation preserves text and its separate audio warning',async t=>{
  t.mock.method(globalThis,'fetch',async()=>response({translation:'Hola',audio_warning:'Speaker unavailable'}));
  const result=await apiRequest('translation/confirm',{},undefined,1000);
  assert.equal(result.translation,'Hola');assert.equal(result.audio_warning,'Speaker unavailable');
});
test('timed out tracked requests notify the backend cancellation endpoint',async t=>{
  const urls=[];
  t.mock.method(globalThis,'fetch',(url,options)=>{
    urls.push(url);
    if(url.endsWith('/translation/cancel'))return Promise.resolve(response({status:'cancelling'}));
    return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true}));
  });
  await assert.rejects(apiRequest('translation/confirm',{job_id:'a'.repeat(32)},undefined,10),/took too long/);
  assert.ok(urls.some(url=>url.endsWith('/translation/cancel')));
});
test('explicit cancellation retains AbortError instead of reporting connection failure',async t=>{
  t.mock.method(globalThis,'fetch',(_url,options)=>new Promise((resolve,reject)=>{
    if(options.signal.aborted)reject(new DOMException('Aborted','AbortError'));
    else options.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true});
  }));
  const controller=new AbortController();const pending=apiRequest('translation/confirm',{},controller.signal,1000);controller.abort();
  await assert.rejects(pending,{name:'AbortError'});
});
test('structured validation failures produce a readable error',async t=>{
  t.mock.method(globalThis,'fetch',async()=>response({detail:[{msg:'Invalid'}]},false,422));
  await assert.rejects(apiRequest('translation/confirm',{},undefined,1000),/Request failed \(422\)/);
});
