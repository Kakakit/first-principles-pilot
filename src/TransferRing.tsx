import type {TransferJob} from './projectTransfers';
import {transferPercent,transferStatus} from './fileTransferDisplay';

export default function TransferRing({job}:{job:TransferJob}){
 const percent=transferPercent(job);
 return <span className="transfer-ring" role="progressbar" aria-label={job.name+' 下载进度'}
  aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-valuetext={transferStatus(job)+' '+percent+'%'}>
  <svg viewBox="0 0 40 40" aria-hidden="true">
   <circle cx="20" cy="20" r="17"/>
   <circle className="transfer-fill" cx="20" cy="20" r="17" pathLength="100" strokeDasharray="100" strokeDashoffset={100-percent}/>
  </svg>
  <span>{percent}%</span>
 </span>;
}
