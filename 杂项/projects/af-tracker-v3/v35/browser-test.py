"""Run offline interaction tests on a temporary copy of the built page."""
import html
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
 requireOK($('scene').length===13 && $('holdOut').value==='350 ms','initialization');
 requireOK(innerWidth===Number(frameElement.width),'viewport width '+innerWidth);
 requireOK(document.documentElement.scrollWidth<=innerWidth+1,'overflow');
 for(const id of ['screen','seek','frame','metrics','ranges','heat','detail','budget']){
   const rect=$(id).getBoundingClientRect();requireOK(rect.left>=0&&rect.right<=innerWidth+1,'clipping '+id);
 }
 requireOK($('budget').textContent.includes(BENCH.stateBytes+' B'),'budget');
 requireOK($('heat').querySelectorAll('button').length===16&&$('detail').textContent.includes('180.30'),'timing heatmap');
 $('heat').querySelector('[data-hz="15"][data-delay="50"]').click();
 change('series','fast');change('measure','visible_p95_px');
 requireOK($('timingTitle').textContent.includes('15 Hz')&&$('detail').textContent.includes('33.87')&&$('heat').querySelector('[aria-pressed="true"]').textContent==='33.9','timing detail');
 requireOK(!$('fast').checked&&$('status').textContent==='PREVIEW'&&$('pd').textContent.includes('跳过'),'preview');
 const position=$('seek').value;
 click('twin');requireOK($('scene').value==='12'&&$('seek').value===position&&$('metrics').textContent.includes('遮挡时采纳他框'),'paired annotation');
 click('twin');requireOK($('scene').value==='11'&&$('seek').value===position,'return annotation');
 click('fast');requireOK($('status').textContent==='TRACK'&&$('ref').value==='v34'&&$('reason').textContent.includes('两次确认'),'early acceptance');
 click('reset');requireOK(!$('fast').checked&&$('status').textContent==='PREVIEW','reset preview');
 change('scene',0);
 click('event');requireOK($('reason').textContent.includes('候选')&&$('risk').textContent,'ambiguity');
 click('next');requireOK($('count').textContent.includes('扫描 0'),'duplicate');
 click('back');click('grid');click('truth');click('play');requireOK($('play').textContent.includes('暂停'),'play');click('play');
 change('scene',10);requireOK($('ref').value==='jump','shock control');
 click('shock');click('reset');requireOK($('shock').checked,'reset');
 change('scene',4);change('hz',10);change('delay',80);
 requireOK($('ref').value==='fast'&&$('stats').textContent.includes('60 / 360'),'low rate');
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
 const gap=NativeLab.sample(11,{fps:60,hz:10,delay:80});
 for(const f of gap.frames.slice(144)){
   const b=NativeLab.unpack(f.block),v=new DataView(b.buffer);v.setUint32(0,v.getUint32(0,true)+1,true);f.block=NativeLab.hex(b);
 }
 await imports(new File([JSON.stringify(gap)],'gap.json'));click('fast');$('seek').value='144';$('seek').oninput();
 requireOK($('reason').textContent.includes('发布不连续')&&$('status').textContent==='REACQUIRE'&&$('why').textContent.includes('2 / 3'),'skipped publication');
 click('reset');
 await imports(new File(demo.frames.slice(0,12).map(f=>NativeLab.unpack(f.block)),'sample.bin'));
 requireOK($('seek').max==='11'&&$('notice').textContent.includes('估算'),'bin');
 await imports(new File(['bad'],'bad.bin'));requireOK($('error').textContent.includes('失败'),'bad length');
 change('scene',9);requireOK(!$('fps').disabled&&!$('error').textContent,'recover');
 parent.document.body.setAttribute('data-lab','pass');
}catch(e){parent.document.body.setAttribute('data-lab','fail-'+e.message);}
})();
</script>'''

page = HERE.parent / 'AF-Lab-v3.5.html'
source = page.read_text(encoding='utf-8')
assert 'src="' not in source and source.count('</body>') == 1
with TemporaryDirectory(prefix='aflab-test-') as tmp:
    copy = Path(tmp, 'smoke.html')
    def stage(width, height, check):
        doc = source.replace('</body>', TEST + '</body>') if check else source
        wrapper = ('<!doctype html><meta charset="utf-8"><body style="margin:0">'
                   f'<iframe style="display:block;border:none" width="{width}" height="{height}" '
                   f'srcdoc="{html.escape(doc, quote=True)}"></iframe></body>')
        copy.write_text(wrapper, encoding='utf-8')
    common = [APP, '--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
              '--disable-sync', '--disable-component-update', '--user-data-dir='+tmp+'/profile', '--virtual-time-budget=20000']
    for width in [1440, 390, 320]:
        stage(width, 1250, True)
        result = subprocess.run([*common, f'--window-size={max(width+30,600)},1300', '--dump-dom', copy.as_uri()],
                                capture_output=True, check=True, text=True, timeout=50)
        body_attrs = result.stdout.partition('<body')[2].partition('>')[0]
        if ' data-lab="pass"' not in body_attrs:
            raise RuntimeError(f'viewport {width}: {body_attrs[:120]}')
        print('PASS browser controls, manual, export, import and recovery', width)
    for width, height in [(1440, 2180), (390, 3450)]:
        stage(width, height, False)
        target = HERE / f'timing-{width}.png'
        subprocess.run([*common, f'--window-size={width},{height}', '--run-all-compositor-stages-before-draw',
                        '--screenshot='+str(target), copy.as_uri()], capture_output=True, check=True, timeout=50)
        if target.stat().st_size < 45000:
            raise RuntimeError(f'incomplete screenshot at {width}')
