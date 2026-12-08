import {group} from './model.js';

const VOLUME_TOLERANCE = 1e-6; // Å³/atom, for roundoff in the lattice determinant.
const MEV_PER_MRY = 13.605693122990;
const ENERGY_DEFINITION = ['pseudopotentials','GGA','METAGGA','IVDW','LSORBIT','LNONCOLLINEAR',
 'LDAU','LDAUTYPE','LDAUU','LDAUJ','LDAUL','LASPH'];

function referenceAt(volume, reference) {
 const next = reference.findIndex(point => point.volume >= volume);
 const right = next < 0 ? reference.length : next;
 const upper = reference[right];
 const lower = reference[right - 1];
 const upperDistance = upper ? upper.volume - volume : Infinity;
 const lowerDistance = lower ? volume - lower.volume : Infinity;
 if (Math.min(upperDistance,lowerDistance) <= VOLUME_TOLERANCE) {
  const match = upperDistance <= lowerDistance ? upper : lower;
  return {energy:match.energy, method:'matched', source_ids:[match.id]};
 }
 if (!lower || !upper) return null;
 const weight = (volume - lower.volume) / (upper.volume - lower.volume);
 return {energy:lower.energy + weight * (upper.energy - lower.energy),
  method:'linear', source_ids:[lower.id, upper.id]};
}

export function relativeReport(data, state) {
 const groups = new Map();
 const report = {schema:'fpilot.pressure-eos.delta-energy.v1', reference:state.relativeReference,
  volume_unit:'Å³/atom', energy_unit:state.relativeUnit, energy_field:state.energy,
  volume_match_tolerance:VOLUME_TOLERANCE, series:[], notices:[]};
 const excluded = new Set(state.excluded);
 for (const point of data.points) {
  const name = group(point, state);
  if (!groups.has(name)) groups.set(name, []);
  const energy = point.values[state.energy], volume = point.values.volume_a3;
  if (excluded.has(point.id) || point.fit_blockers.length || !Number.isFinite(energy) ||
      !Number.isFinite(volume) || volume <= 0 || !Number.isFinite(point.n_atoms) || point.n_atoms <= 0) continue;
  groups.get(name).push({id:point.id, label:point.label, formula:point.formula,
   settings:point.settings_signature, signature:point.group_signature ?? point.group,
   volume:volume / point.n_atoms, energy:energy / point.n_atoms});
 }

 const usable = new Map();
 for (const [name, points] of groups) {
  points.sort((a,b) => a.volume - b.volume);
  let reason;
  if (!points.length) reason = '没有通过数据检查的能量点';
  else if (!points[0].formula || !points[0].settings || points.some(p => p.formula !== points[0].formula || p.signature !== points[0].signature)) {
   reason = '组内组成或设置不一致，或缺少相关证据';
  } else if (points.some((p,i) => i > 0 && p.volume - points[i-1].volume <= VOLUME_TOLERANCE)) {
   reason = '存在重复体积点，请拆组或取消多余点的勾选';
  }
  if (reason) report.notices.push(`${name} · ${reason}`);
  else usable.set(name, points);
 }

 const reference = usable.get(state.relativeReference);
 if (!reference) {
  report.notices.unshift(state.relativeReference?'所选参考组不可用，请检查分组与数据点。':'请选择一组作为参考零线。');
  return report;
 }

 const factor = state.relativeUnit === 'mRy/atom' ? 1000 / MEV_PER_MRY : 1000;
 for (const [name, points] of usable) {
  const isReference = name === state.relativeReference;
  const referenceSettings = reference[0].settings, settings = points[0].settings;
  const settingsDiff = [...new Set([...Object.keys(referenceSettings),...Object.keys(settings)])]
   .filter(key => JSON.stringify(referenceSettings[key]) !== JSON.stringify(settings[key]));
  const incompatible = settingsDiff.filter(key => ENERGY_DEFINITION.includes(key));
  if (points[0].formula !== reference[0].formula || incompatible.length) {
   report.notices.push(`${name} · 与参考组的${incompatible.length?'能量设置不同（'+incompatible.join('、')+'）':'组成不同'}，已跳过`);
   continue;
  }
  const plotted = [];
  for (const point of points) {
   const baseline = referenceAt(point.volume, reference);
   if (!baseline) continue;
   plotted.push({value:[point.volume, (point.energy - baseline.energy) * factor],
    source_id:point.id, label:point.label, energy_ev_atom:point.energy, reference_ev_atom:baseline.energy,
    method:baseline.method, reference_source_ids:baseline.source_ids});
  }
  if (!plotted.length) {
   report.notices.push(`${name} · 参考范围内没有可比较的采样点`);
   continue;
  }
  if (settingsDiff.length) report.notices.push(`${name} · 设置有差异（${settingsDiff.join('、')}），请核对能量差的可比性`);
  if (plotted.length < points.length) report.notices.push(`${name} · 已省略参考体积范围外的 ${points.length - plotted.length} 点`);
  report.series.push({group:name, name:isReference?`${name}（参考）`:name, is_reference:isReference, points:plotted});
 }
 if (report.series.every(series => series.is_reference)) report.notices.unshift('当前只有参考零线。请至少加入一组可比较的扫描点。');
 return report;
}

export function relativeCsv(report) {
 const header = ['group','reference_group','source_id','source_label',`volume [${report.volume_unit}]`,
  `delta_energy [${report.energy_unit}]`,'energy_field','energy [eV/atom]','reference_energy [eV/atom]',
  'reference_method','reference_source_ids'];
 const rows = report.series.flatMap(series => series.points.map(point => [series.group,report.reference,
  point.source_id,point.label,...point.value,report.energy_field,point.energy_ev_atom,point.reference_ev_atom,
  point.method,point.reference_source_ids.join(' ')]));
 return '\uFEFF'+[header,...rows].map(row => row.map(v => '"'+String(v).replaceAll('"','""')+'"').join(',')).join('\r\n');
}
