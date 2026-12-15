'use strict';
const fs = require('node:fs'), path = require('node:path');
const {execFileSync} = require('node:child_process');
process.chdir(__dirname);
const read = name => fs.readFileSync(name,'utf8');
if(!process.argv.includes('--page-only')){
  const bin=process.env.LLVM_BIN || '/opt/homebrew/opt/llvm/bin';
  const cc=process.env.CLANG || (fs.existsSync(path.join(bin,'clang')) ? path.join(bin,'clang') : 'clang');
  execFileSync(cc,['--target=wasm32','-std=c11','-O2','-Wall','-Wextra','-Werror',
    '-ffreestanding','-fno-builtin','-nostdlib','-Wl,--no-entry','-Wl,--strip-all',
    '-Wl,--export=af_step','-Wl,--export=state_bytes','-Wl,--export=out_bytes',
    '-Wl,--export=__heap_base','-Wl,--export-memory','-Wl,-z,stack-size=8192',
    '-Wl,--initial-memory=65536','-Wl,--max-memory=65536','selector.c','-o','selector.wasm'],{stdio:'inherit'});
}
const bytes=fs.readFileSync('selector.wasm');
if(!WebAssembly.validate(bytes))throw Error('Invalid WASM');
console.log(`selector.wasm ${bytes.length} B`);
if(!process.argv.includes('--core')){
  const scripts=['../engine.js','../scenes.js','../camera.js','../stability.js','lab.js','ui.js'];
  const bench=JSON.parse(read('bench.json'));
  if(bench.optimization!=='O2')throw Error('发布页面要求标准 O2 测量记录');
  for(const file of ['selector.c','selector.wasm','vectors.js','lab.js']){
    const hash=require('node:crypto').createHash('sha256').update(fs.readFileSync(file)).digest('hex').slice(0,16);
    if(hash!==bench.signature?.[file])throw Error(`测量记录与 ${file} 不匹配，请重新生成向量和 ARM64 测量`);
  }
  const timingMeta=JSON.parse(read('timing-meta.json'));
  for(const file of ['timing.csv','sparse.js','lab.js','selector.wasm','../engine.js','../camera.js']){
    const hash=require('node:crypto').createHash('sha256').update(fs.readFileSync(file)).digest('hex').slice(0,16);
    if(hash!==timingMeta[file])throw Error(`时序测量与 ${file} 不匹配，请重跑 node sparse.js --report`);
  }
  const [header,...lines]=read('timing.csv').trim().split(/\r?\n/).map(line=>line.split(','));
  const timing=lines.map(row=>Object.fromEntries(header.map((key,i)=>[key,key==='variant'?row[i]:Number(row[i])])));
  if(timing.length!==32||timing.some(r=>r.seeds!==30||!['fast','preview'].includes(r.variant)))throw Error('时序表不完整');
  for(const hz of [10,15,30,60])for(const delay of [16,33,50,80])for(const variant of ['preview','fast']){
    if(timing.filter(r=>r.hz===hz&&r.delay===delay&&r.variant===variant).length!==1)throw Error('时序组合缺失或重复');
  }
  const body=`'use strict';\nconst CORE_DATA='${bytes.toString('base64')}';\nconst BENCH=${JSON.stringify(bench)};\nconst TIMING=${JSON.stringify(timing)};\n`+
    scripts.map(read).join('\n;\n');
  if(/<\/script/i.test(body))throw Error('Unexpected closing script');
  const html=read('view.html').replace('<!-- INLINE -->',()=>`<script>\n${body}\n</script>`);
  if(!html.includes('const CORE_DATA='))throw Error('Missing inline script');
  fs.writeFileSync('../AF-Lab-v3.5.html',html);
  console.log('Built AF-Lab-v3.5.html');
}
