import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {parse}=createRequire(import.meta.url)('internal/deps/acorn/acorn/dist/acorn');
const binary={'+':(a,b)=>a+b,'-':(a,b)=>a-b,'*':(a,b)=>a*b,'/':(a,b)=>a/b,'%':(a,b)=>a%b,'**':(a,b)=>a**b,
 '===':(a,b)=>a===b,'!==':(a,b)=>a!==b,'==':(a,b)=>a===b,'!=':(a,b)=>a!==b,'>':(a,b)=>a>b,'<':(a,b)=>a<b,'>=':(a,b)=>a>=b,'<=':(a,b)=>a<=b};
const strings=['trim','toLowerCase','startsWith','includes','slice','indexOf','endsWith','substring'];
const calls={'Math.min':Math.min,'Math.max':Math.max,'Math.pow':Math.pow,'Math.floor':Math.floor,'Math.ceil':Math.ceil,'Math.abs':Math.abs,'Math.round':Math.round,'Number.isInteger':Number.isInteger,'Number.isSafeInteger':Number.isSafeInteger};
const name=n=>{assert(n?.type==='Identifier'&&/^[a-zA-Z_$][\w$]*$/.test(n.name));return n.name;};
const own=(o,k)=>Object.hasOwn(o,k);
export function compile(body,args){
 assert(typeof body==='string'&&body.length<=2300);
 const p=parse('function candidate('+args.join(',')+'){\n'+body+'\n}',{ecmaVersion:'latest'});
 assert.equal(p.body.length,1); const b=p.body[0];assert.equal(b.type,'FunctionDeclaration');assert.equal(b.body.end,('function candidate('+args.join(',')+'){\n'+body+'\n}').length);
 let count=0; 
 function check(n){
  if(!n)return;
  assert(++count<460,'AST too large');
  switch(n.type){
   case 'BlockStatement':n.body.forEach(check);return;
   case 'IfStatement':check(n.test);check(n.consequent);check(n.alternate);return;
   case 'ForStatement':check(n.init);check(n.test);check(n.update);check(n.body);return;
   case 'WhileStatement':check(n.test);check(n.body);return;
   case 'ContinueStatement':case 'BreakStatement':return;
   case 'ReturnStatement':case 'ExpressionStatement':check(n.argument??n.expression);return;
   case 'VariableDeclaration':assert(['let','const'].includes(n.kind));for(const d of n.declarations){name(d.id);check(d.init);}return;
   case 'Literal':assert(n.value===null||['boolean','string','number'].includes(typeof n.value));return;
   case 'Identifier':name(n);return;
   case 'BinaryExpression':assert(own(binary,n.operator));check(n.left);check(n.right);return;
   case 'LogicalExpression':assert(['&&','||','??'].includes(n.operator));check(n.left);check(n.right);return;
   case 'UnaryExpression':assert(['!','+','-','typeof'].includes(n.operator));check(n.argument);return;
   case 'ConditionalExpression':check(n.test);check(n.consequent);check(n.alternate);return;
   case 'AssignmentExpression':assert(['=','+=','-=','*='].includes(n.operator));name(n.left);check(n.right);return;
   case 'UpdateExpression':assert(['++','--'].includes(n.operator));name(n.argument);return;
   case 'MemberExpression':check(n.object);if(n.computed)check(n.property);else assert.equal(name(n.property),'length');return;
   case 'CallExpression':{
    const c=n.callee;assert(c.type==='MemberExpression'&&!c.computed&&!n.optional);
    const method=name(c.property),key=c.object.type==='Identifier'?c.object.name+'.'+method:'';
    if(!own(calls,key)){assert(strings.includes(method));check(c.object);}
    n.arguments.forEach(check);return;
   }
   default:throw Error('Rejected syntax: '+n.type);
  }
 }
 check(b.body);
 return function(...input){
  const env=new Map(args.map((k,i)=>[k,input[i]]));let fuel=5500;
  const tick=()=>assert(--fuel>0,'Step budget reached');
  const get=k=>{assert(env.has(k),'Unknown variable: '+k);return env.get(k);};
  function expr(n){
   if(!n)return undefined;tick();
   switch(n.type){
    case 'Literal':return n.value;
    case 'Identifier':return get(n.name);
    case 'UnaryExpression':{const a=expr(n.argument);switch(n.operator){case '!':return !a;case '+':return +a;case '-':return -a;case 'typeof':return typeof a;}}
    case 'LogicalExpression':{const a=expr(n.left);return n.operator==='&&'?a&&expr(n.right):n.operator==='||'?a||expr(n.right):a??expr(n.right);}
    case 'BinaryExpression':return binary[n.operator](expr(n.left),expr(n.right));
    case 'ConditionalExpression':return expr(n.test)?expr(n.consequent):expr(n.alternate);
    case 'MemberExpression':{
     const a=expr(n.object);assert(Array.isArray(a)||typeof a==='string');
     if(!n.computed)return a.length;
     const k=expr(n.property);assert(Number.isInteger(k));return k>=0&&k<a.length?a[k]:undefined;
    }
    case 'AssignmentExpression':{const k=n.left.name,a=get(k),v=expr(n.right),out=n.operator==='='?v:binary[n.operator[0]](a,v);env.set(k,out);return out;}
    case 'UpdateExpression':{const k=n.argument.name,a=get(k),out=a+(n.operator==='++'?1:-1);env.set(k,out);return n.prefix?out:a;}
    case 'CallExpression':{const c=n.callee,m=c.property.name,key=c.object.type==='Identifier'?c.object.name+'.'+m:'',a=n.arguments.map(expr);
     if(own(calls,key))return calls[key](...a);
     const str=expr(c.object);assert.equal(typeof str,'string');return String.prototype[m].apply(str,a);
    }
    default:throw Error('Not an expression');
   }
  }
  function stmt(n){
   if(!n)return;tick();
   switch(n.type){
    case 'BlockStatement':for(const x of n.body){const r=stmt(x);if(r)return r;}return;
    case 'IfStatement':return stmt(expr(n.test)?n.consequent:n.alternate);
    case 'ForStatement':case 'WhileStatement':
     if(n.init)n.init.type==='VariableDeclaration'?stmt(n.init):expr(n.init);
     while(!n.test||expr(n.test)){tick();const r=stmt(n.body);if(r?.kind==='return')return r;if(r?.kind==='break')break;if(n.update)expr(n.update);}return;
    case 'VariableDeclaration':for(const x of n.declarations)env.set(x.id.name,expr(x.init));return;
    case 'ExpressionStatement':expr(n.expression);return;
    case 'ReturnStatement':return {kind:'return',value:expr(n.argument)};
    case 'BreakStatement':return {kind:'break'};
    case 'ContinueStatement':return {kind:'continue'};
    default:throw Error('Not a statement');
   }
  }
  return stmt(b.body)?.value;
 }
}

