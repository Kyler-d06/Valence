import {compile} from './checked_gate.mjs';
import {readFileSync} from 'node:fs';
const {body,args,values}=JSON.parse(readFileSync(0,'utf8'));
console.log(JSON.stringify({got:compile(body,args)(...values)}));
