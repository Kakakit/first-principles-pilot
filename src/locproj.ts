export const orbitals=['s','p','d','f','py','pz','px','dxy','dyz','dz2','dxz','dx2-y2'];
export const radialMethods=[['Pr','PAW 投影子'],['Ps','PAW 赝分波'],['Hy','类氢函数']];
export type Projection={orbital:string;method:string};
export function readProjections(value:string|null){
 const sites=new Map<number,Projection>();
 if(!value)return sites;
 const body=value.trim().replace(/^"([^"]+)"$/,'$1');
 for(const line of body.split(/\r?\n/)){
  const match=/^\s*([1-9]\d*(?:[ \t]+[1-9]\d*)*)\s*:\s*([\w-]+)\s*:\s*(Pr|Ps|Hy)\s*$/i.exec(line);
  if(!match||!orbitals.includes(match[2].toLowerCase()))return null;
  const method=radialMethods.find(([id])=>id.toLowerCase()===match[3].toLowerCase())![0];
  for(const site of match[1].split(/\s+/).map(Number)){
   if(sites.has(site))return null;
   sites.set(site,{orbital:match[2].toLowerCase(),method});
  }
 }
 return sites;
}
export function writeProjections(sites:Map<number,Projection>){
 const rows=new Map<string,number[]>();
 for(const [site,p] of [...sites].sort(([a],[b])=>a-b)){
  const key=p.orbital+' : '+p.method;
  if(!rows.has(key))rows.set(key,[]);
  rows.get(key)!.push(site);
 }
 const lines=[...rows].map(([key,ids])=>ids.join(' ')+' : '+key);
 return lines.length>1?'"'+lines.join('\n')+'"':lines[0]??null;
}
