import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
const {parse}=createRequire(import.meta.url)('internal/deps/acorn/acorn/dist/acorn');
const {code,name,inputs}=JSON.parse(readFileSync(0,'utf8'));
const parsed=inputs && code.includes('=>') && !code.startsWith('function ') ? 'const '+name+' = '+code+';' : code;
const tree=parse(parsed,{ecmaVersion:'latest',sourceType:'module'});
let matches=[];
for(const node of tree.body){
 const n=node.declaration??node;
 if(n.type==='FunctionDeclaration'&&n.id.name===name) matches.push(n);
 if(n.type==='VariableDeclaration')
   for(const d of n.declarations) if(d.id.name===name && d.init?.type==='ArrowFunctionExpression')matches.push(d.init);
}
if(matches.length!==1)throw Error('Need a unique top-level function');
const f=matches[0];
if(f.async||f.generator||!f.params.every(n=>n.type==='Identifier'))throw Error('Unsupported signature');
const source=parsed.slice(f.start,f.end);
const args=f.params.map(p=>p.name);
if(!inputs){
 console.log(JSON.stringify({source,args,arrow:f.type==='ArrowFunctionExpression',
   start:[...code.slice(0,f.start)].length,end:[...code.slice(0,f.end)].length}));
}else{
 if(source!==code)throw Error('Extra statements');
 function inspect(n){
   if(!n||typeof n!=='object')return;
   if(['NewExpression','ImportExpression','ThisExpression','WithStatement','TaggedTemplateExpression','ClassExpression','ClassDeclaration'].includes(n.type))throw Error('Unsupported operation');
   if(n.type==='Identifier' && /^(process|require|globalThis|global|eval|Function|constructor|prototype|__proto__|fetch|WebAssembly|Proxy|Reflect|Atomics|SharedArrayBuffer)$/.test(n.name))throw Error('Forbidden binding');
   for(const v of Object.values(n))inspect(v);
 }
 inspect(f);
 const result=inputs.map(input=>{
   try{
     const value=runInNewContext('("use strict", ('+source+')(...'+JSON.stringify(input)+'))',Object.create(null),
       {timeout:150,contextCodeGeneration:{strings:false,wasm:false},microtaskMode:'afterEvaluate'});
     if(value===undefined)throw Error('undefined');
     return {value};
   }catch{return {error:true}}
 });
 console.log(JSON.stringify(result));
}
