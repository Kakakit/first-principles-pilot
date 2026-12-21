type Layout='summary'|'list'|'compact'|'workspace';

export default function RecordPlaceholder({label,layout='summary'}:{label:string;layout?:Layout}){
 const list=layout==='list'||layout==='workspace';
 return <div className="record-placeholder" data-layout={layout} role="status" aria-label={label}>
  <div aria-hidden="true">
   {layout!=='compact'&&<div className="placeholder-heading"><i/><i/></div>}
   {!list&&<div className="placeholder-metrics">{[1,2,3].map(n=><div key={n}><i/><i/></div>)}</div>}
   {layout!=='compact'&&Array.from({length:layout==='workspace'?5:list?3:2},(_,i)=>
    <div key={i} className="placeholder-row"><i/><i/><i/></div>)}
  </div>
 </div>;
}
