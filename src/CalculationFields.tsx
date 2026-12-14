import type CalculationWorkspace from './CalculationWorkspace';
import type ConfigurationPage from './ConfigurationPage';
import ParameterPanel from './ParameterPanel';
import InputPanel from './InputPanel';
import WannierPanel from './WannierPanel';
import {calculationKind} from './scanNodes';

type Slots=Parameters<Parameters<typeof ConfigurationPage>[0]['children']>;
type Props={workspace:Parameters<typeof CalculationWorkspace>[0];slots:Slots;batchBaseline?:boolean};

// Single runs and independent scans edit the same base inputs. Only the
// owner of the page chooses whether to freeze one input or a batch.
export default function CalculationFields({workspace:props,slots,batchBaseline=false}:Props){
 const {project,nodeId,onReview}=props;
 const node=project.nodes.find(item=>item.id===nodeId)!;
 const [footer,preview,showPreview,editor]=slots;
 if(batchBaseline&&calculationKind(node,project)==='wannier90')return <WannierPanel key={nodeId} project={project}
   initialNodeId={nodeId} embedded view="config" batchBaseline onDraft={props.onWannierDraft}
   previewHost={preview} onShowFiles={showPreview} reviewFooter={footer}/>;
 return <>
   <ParameterPanel key={nodeId} layoutEditor={editor} previewHost={preview} onShowFiles={showPreview} onFileDraft={props.onDraft} continuous onSource={value=>props.onSource(nodeId,value)} project={project} initialNodeId={nodeId} embedded onLayer={props.onLayer} onTemplates={props.onTemplates} onNumWann={props.onNumWann} onProjections={props.onProjections}/>
   <InputPanel batchBaseline={batchBaseline} reviewFooter={batchBaseline?null:footer} project={project} initialNodeId={nodeId} embedded onDraft={props.onDraft} onSharedPotcar={props.onSharedPotcar} onReview={batchBaseline?undefined:onReview}/>
 </>;
}
