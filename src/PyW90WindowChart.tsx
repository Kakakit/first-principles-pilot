import type {Candidate,MeshReport,WindowCheck} from './pyw90Advice';

type Group='outer'|'frozen';
type Props={report:MeshReport;group?:Group;rows?:Candidate[];onPreview?:(row:Candidate)=>void};
const energy=(n:number)=>Number(n.toFixed(4)).toString();
const name={outer:'外窗',frozen:'冻窗'};

export default function PyW90WindowChart({report,group,rows=[],onPreview}:Props){
 const {current,basis,fermi_eV}=report;
 const intervals:{check:WindowCheck;kind:Group;candidate?:Candidate;label:string}[]=[];
 if(group!=='frozen')intervals.push({check:current,kind:'outer',label:'当前外窗'});
 if(current.frozen&&group!=='outer')intervals.push({check:current,kind:'frozen',label:'当前冻窗'});
 if(group)rows.forEach((row,i)=>intervals.push({check:row.check,kind:group,candidate:row,label:name[group]+' '+(i+1)}));
 const bars=intervals.flatMap(item=>{
   const w=item.check.relative_windows_eV;
   const [lo,hi]=item.kind==='outer'?[w.dis_win_min,w.dis_win_max]:[w.dis_froz_min,w.dis_froz_max];
   const counts=item.check[item.kind];
   if(lo==null||hi==null||!counts)return [];
   return [{...item,lo,hi,counts}];
 });
 if(!bars.length)return null;
 const min=Math.floor(Math.min(0,...bars.map(b=>Math.min(b.lo,b.hi))));
 const max=Math.max(min+1,Math.ceil(Math.max(0,...bars.map(b=>Math.max(b.lo,b.hi)))));
 const pct=(x:number)=>100*(x-min)/(max-min)+'%';
 const gaps=report.gaps.map(g=>({band:g.lower_band,lo:g.i_max-fermi_eV,hi:g['i+1_min']-fermi_eV,width:g.width_eV}))
   .filter(g=>g.hi>=min&&g.lo<=max);
 const marks=<><i className="pw-fermi" style={{left:pct(0)}}/>{gaps.map(g=><i className="pw-gap" key={g.band}
   title={'带 '+g.band+' / '+(g.band+1)+' · '+energy(g.lo)+' ～ '+energy(g.hi)+' eV'}
   style={{left:pct(Math.max(min,g.lo)),width:100*(Math.min(max,g.hi)-Math.max(min,g.lo))/(max-min)+'%'}}/>)}</>;
 return <section className="pw-chart" aria-label="能窗与逐 k 点态数">
   <div className="pw-legend"><strong>逐 k 点态数</strong><span>外窗 ≥ {basis.num_wann} · 冻窗 ≤ {basis.num_wann}</span></div>
   <div className="pw-legend"><span>各行按整组窗口判定</span><span>┆ 费米能级</span><span className="pw-gap-key">全局能隙</span><span>E−E_F / eV</span></div>
   <div className="pw-scroll">
    <div className="pw-axis">{[0,1,2,3,4].map(i=><span key={i} style={{left:i*25+'%'}}>{energy(min+(max-min)*i/4)}</span>)}</div>
    {bars.map(({check,counts,lo,hi,label,candidate},i)=><div key={i} className="pw-row" data-valid={check.valid}>
      <div className="pw-line"><strong>{label}</strong><span>{energy(lo)} ～ {energy(hi)}</span>
        <b>{counts.min===counts.max?counts.min:counts.min+'–'+counts.max} 态</b>
        <span className="pw-verdict">{check.valid?'✓ 可行':'× 不可行'}</span>
        {candidate&&<button type="button" className="text-button" disabled={!onPreview} aria-label={'预览'+label} onClick={()=>onPreview?.(candidate)}>预览</button>}
      </div>
      <div className="pw-track"><i className="pw-block" style={{left:pct(Math.min(lo,hi)),width:100*Math.abs(hi-lo)/(max-min)+'%'}}/>{marks}</div>
      {typeof candidate?.percent==='number'&&<small>所选轨道贡献 {(candidate.percent*100).toFixed(2)}%</small>}
      {candidate&&check.errors.map(error=><small key={error}>{error}</small>)}
      {candidate&&!check.analysis_range_covered&&<small>外窗未覆盖整个分析区间</small>}
    </div>)}
   </div>
   {!group&&current.errors.map(error=><div key={error}>{error}</div>)}
   <div className="pw-gap-list">{gaps.length?gaps.map(g=><span key={g.band}>带 {g.band}/{g.band+1}　{energy(g.lo)} ～ {energy(g.hi)} eV · 宽 {energy(g.width)} eV</span>):'图示范围内未检出大于 0.004 eV 的全局能隙'}</div>
   <small>依据接口 .eig 的 {report.nkpts} 个 k 点。可行仅表示窗口约束通过，拟合质量需另做能带对比。</small>
 </section>;
}
