import {compile} from './checked_gate.mjs';
import {readFileSync} from 'node:fs';
import {Script,createContext} from 'node:vm';
import {isDeepStrictEqual as equal} from 'node:util';
const {units,bodies,chains}=JSON.parse(readFileSync(0,'utf8'));
const results={};
const functions=units.map(({args,tests},i)=>{
  const body=bodies[i];
  // The allowlisted interpreter first. Require the native engine to agree too.
  const interpret=compile(body,args);
  const ctx=createContext({}, {codeGeneration:{strings:false,wasm:false}});
  const program=new Script('("use strict", (function('+args.join(',')+'){\n"use strict";\n'+body+'\n})(...values))');
  function evaluate(values){
    const expected=interpret(...values);
    ctx.values=values;
    const actual=program.runInContext(ctx,{timeout:100});
    if(!equal(actual,expected)) throw Error("Native and restricted evaluation disagree");
    return actual;
  }
  tests.forEach(([input,want],k)=>{results[i+':'+k]=equal(evaluate(input),want)});
  return evaluate;
});
chains.forEach(([input,want],k)=>{
  let value=input;
  for(const fn of functions)value=fn([value]);
  results['chain:'+k]=equal(value,want);
});
console.log(JSON.stringify(results));
