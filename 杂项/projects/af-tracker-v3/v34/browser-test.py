"""Run offline interaction tests on a temporary copy of the built page."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
APP = os.getenv('EDGE', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge')
TEST = '''<script>
(async()=>{
const $=id=>document.getElementById(id);
const requireOK=(v,msg)=>{if(!v)throw Error(msg)};
const change=(id,value)=>{ $(id).value=value; $(id).dispatchEvent(new Event('change')); };
const click=id=>$(id).click();
const imports=async file=>{await $('file').onchange({target:{files:[file],value:''}});};
try{
 requireOK($('scene').length===11 && $('holdOut').value==='350 ms','initialization');
 requireOK(document.documentElement.scrollWidth<=innerWidth+1,'overflow');
 requireOK($('budget').textContent.includes(BENCH.stateBytes+' B'),'budget');
 click('event');requireOK($('reason').textContent.includes('候选')&&$('risk').textContent,'ambiguity');
 click('next');requireOK($('count').textContent.includes('扫描 0'),'duplicate');
 click('back');click('grid');click('truth');click('play');requireOK($('play').textContent.includes('暂停'),'play');click('play');
 change('scene',10);requireOK($('ref').value==='jump','shock control');
 click('shock');click('reset');requireOK($('shock').checked,'reset');
 change('scene',4);change('hz',10);change('delay',80);
 requireOK($('ref').value==='bridge'&&$('stats').textContent.includes('60 / 360'),'low rate');
 click('bridge');click('reset');change('fps',24);change('hz',15);
 change('scene',6);requireOK($('count').textContent.includes('扫描 40'),'full snapshot');
 change('ref','v32');change('ref','off');
 const demo=NativeLab.sample(0,{fps:30,hz:30,delay:0});
 const files=[];URL.createObjectURL=blob=>{files.push(blob);return 'blob:offline-test'};
 HTMLAnchorElement.prototype.click=()=>{};
 await imports(new File([JSON.stringify(demo)],'sample.json'));
 requireOK($('scene').value==='local'&&$('fps').disabled,'json');
 $('screen').onclick({offsetX:$('screen').clientWidth*130/1280,offsetY:$('screen').clientHeight*350/720});
 requireOK($('reason').textContent.includes('手动选中')&&!$('undo').disabled,'manual');
 click('save');click('undo');click('csv');
 requireOK(JSON.parse(await files[0].text()).frames[0].manual,'manual export');
 const lines=(await files[1].text()).split('\\r\\n');
 requireOK(lines.length===181&&lines.every(l=>l.split(',').length===lines[0].split(',').length),'csv');
 await imports(new File(demo.frames.slice(0,12).map(f=>NativeLab.unpack(f.block)),'sample.bin'));
 requireOK($('seek').max==='11'&&$('notice').textContent.includes('估算'),'bin');
 await imports(new File(['bad'],'bad.bin'));requireOK($('error').textContent.includes('失败'),'bad length');
 change('scene',9);requireOK(!$('fps').disabled&&!$('error').textContent,'recover');
 document.body.setAttribute('data-lab','pass');
}catch(e){document.body.setAttribute('data-lab','fail-'+e.message);}
})();
</script>'''

page = HERE.parent / 'AF-Lab-v3.4.html'
source = page.read_text(encoding='utf-8')
assert 'src="' not in source and source.count('</body>') == 1
with TemporaryDirectory(prefix='aflab-test-') as tmp:
    copy = Path(tmp, 'smoke.html')
    copy.write_text(source.replace('</body>', TEST + '</body>'), encoding='utf-8')
    common = [APP, '--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
              '--disable-sync', '--disable-component-update', '--user-data-dir='+tmp+'/profile', '--virtual-time-budget=4000']
    for width in [1440, 390]:
        result = subprocess.run([*common, f'--window-size={width},1250', '--dump-dom', copy.as_uri()],
                                capture_output=True, check=True, text=True, timeout=50)
        if '<body data-lab="pass"' not in result.stdout:
            raise RuntimeError(result.stdout.partition('<body')[2][:100])
        print('PASS browser controls, manual, export, import and recovery', width)
    subprocess.run([*common, '--window-size=1440,1310', '--screenshot='+str(HERE/'preview.png'), page.as_uri()],
                   capture_output=True, check=True, timeout=50)
