// 导出当前 PCB 画布的全部几何数据（单位 mil，原样）。先 openDocument 到目标 PCB。
const J=s=>{try{return JSON.parse(s)}catch(e){return s}};
const r={doc:await eda.dmt_SelectControl.getCurrentDocumentInfo()};
r.layers=(await eda.pcb_Layer.getAllLayers()).filter(l=>l.type==='SIGNAL'&&l.layerStatus).map(l=>[l.id,l.name]);
r.lines=(await eda.pcb_PrimitiveLine.getAll()).map(o=>[o.getState_Layer(),o.getState_Net(),o.getState_StartX(),o.getState_StartY(),o.getState_EndX(),o.getState_EndY(),o.getState_LineWidth()]);
r.arcs=(await eda.pcb_PrimitiveArc.getAll()).map(o=>{const q={};for(const k of ['Layer','Net','StartX','StartY','EndX','EndY','ArcAngle','LineWidth'])try{q[k]=o['getState_'+k]()}catch(e){};return q;});
r.vias=(await eda.pcb_PrimitiveVia.getAll()).map(o=>[o.getState_Net(),o.getState_X(),o.getState_Y(),o.getState_Diameter(),o.getState_HoleDiameter()]);
r.pads=(await eda.pcb_PrimitivePad.getAll()).map(o=>{let par='';try{par=o.getState_ParentComponentPrimitiveId()}catch(e){};return [par,o.getState_PadNumber(),o.getState_Net(),o.getState_Layer(),o.getState_X(),o.getState_Y(),o.getState_Rotation(),J(o.getState_Pad()),J(o.getState_Hole())]});
r.comps=[];
for(const c of await eda.pcb_PrimitiveComponent.getAll()){
  const id=c.getState_PrimitiveId(); let bb=null; try{bb=await eda.pcb_Primitive.getPrimitivesBBox([id])}catch(e){}
  const op=J(c.getState_OtherProperty()||'{}'); const fp=J(c.getState_Footprint()||'{}');
  r.comps.push({id,ref:c.getState_Designator(),fp:fp?.name,val:op?.Value||op?.Name||'',layer:c.getState_Layer(),x:c.getState_X(),y:c.getState_Y(),rot:c.getState_Rotation(),bbox:bb&&[bb.minX,bb.minY,bb.maxX,bb.maxY],pads:J(c.getState_Pads()||'[]').map(p=>[p.padNumber,p.net])});
  // 器件焊盘
  try{ const pins=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id); for(const o of pins||[]) r.pads.push([id,o.getState_PadNumber(),o.getState_Net(),o.getState_Layer(),o.getState_X(),o.getState_Y(),o.getState_Rotation(),J(o.getState_Pad()),J(o.getState_Hole())]); }catch(e){}
}
r.polys=(await eda.pcb_PrimitivePolyline.getAll()).map(o=>[o.getState_Layer(),o.getState_Net(),J(o.getState_Polygon()),o.getState_LineWidth()]);
r.pours=(await eda.pcb_PrimitivePour.getAll()).map(o=>[o.getState_Layer(),o.getState_Net(),J(o.getState_ComplexPolygon()),o.getState_PourName()]);
r.fills=(await eda.pcb_PrimitiveFill.getAll()).map(o=>{const q={};for(const k of ['Layer','Net','ComplexPolygon','FillMode'])try{q[k]=J(o['getState_'+k]())}catch(e){};return q;});
try{ r.poured=(await eda.pcb_PrimitivePoured.getAll()).map(o=>{const q={};for(const k of ['Layer','Net','PourFills'])try{q[k]=o['getState_'+k]()}catch(e){};return q;}); }catch(e){r.pouredErr=String(e)}
try{ r.netclasses=await eda.pcb_Drc.getAllNetClasses(); }catch(e){}
try{ r.regions=(await eda.pcb_PrimitiveRegion.getAll()).map(o=>{const q={};for(const k of ['Layer','RuleType','RegionName','ComplexPolygon'])try{q[k]=J(o['getState_'+k]())}catch(e){};return q;}); }catch(e){}

// 封装里的多层填充（第 12 层）= 开槽 / NPTH 定位孔，pcb_PrimitiveFill.getAll() 拿不到，用空间查询取外框
try{ r.slots=[]; let cur; for(let k=0;k<50;k++){ const q=await eda.pcb_Primitive.findPrimitives({layers:[12], limit:200, cursor:cur}); for(const it of q.items||[]) if(it.type==='Fill') r.slots.push([it.designator||'', it.bbox.left, it.bbox.bottom, it.bbox.right, it.bbox.top]); cur=q.nextCursor; if(!q.hasMore) break; } }catch(e){ r.slotsErr=String(e); }
return r;
