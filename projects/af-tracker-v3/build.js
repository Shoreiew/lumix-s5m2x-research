'use strict';
const fs=require('node:fs');
process.chdir(__dirname);
const html=fs.readFileSync('view.html','utf8').replace(/<script src="(engine|scenes|identity|camera|stability|ui).js"><\/script>/g,(_,id)=>`<script>\n${fs.readFileSync(id+'.js','utf8')}\n</script>`);
fs.writeFileSync('AF-Lab-v3.3.html',html);
