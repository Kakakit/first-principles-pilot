import {independentBranch} from '../src/independentBranch';
import test from 'node:test';
import assert from 'node:assert/strict';
import {newProject,parseWorkspace,mergeWorkspace,cleanWorkspace} from '../src/model';
test('project directories survive save and restore while import as new clears the destination',()=>{
 const project=newProject('Directory test');assert.equal(project.remotePathPolicy,'project-directory-v3');
 project.remotePathPolicy='project-directory-v2';project.remoteDirectories={'lab':'/scratch/my-project'};
 const workspace={activeId:project.id,projects:[project]};
 const restored=parseWorkspace(JSON.stringify(workspace));
 assert.deepEqual(restored.projects[0].remoteDirectories,project.remoteDirectories);
 const imported=mergeWorkspace({activeId:'',projects:[]},restored);
 assert.deepEqual(imported.projects[0].remoteDirectories,{});
 assert.equal(imported.projects[0].remotePathPolicy,'project-directory-v3');
 assert.notEqual(imported.projects[0].id,project.id);
 assert.equal(restored.projects[0].remotePathPolicy,'project-directory-v2');
 assert.equal(restored.projects[0].remoteWorkspaceRoot,'$HOME/fpilot');
 assert.deepEqual(restored.projects[0].remoteDirectories,{'lab':'/scratch/my-project'});
});
test('saving an old project does not change its remote directory policy',()=>{
 const project=newProject('Existing project');delete project.remotePathPolicy;delete project.remoteWorkspaceRoot;
 const workspace={activeId:project.id,projects:[project]};
 assert.equal(cleanWorkspace(parseWorkspace(JSON.stringify(workspace))).projects[0].remotePathPolicy,undefined);
});

test('mixed workspace preserves both old layouts while new branches use the compact layout',()=>{
 const legacy=newProject('Legacy'),existing=newProject('Existing',true),fresh=newProject('New');
 delete legacy.remotePathPolicy;
 existing.remotePathPolicy='project-directory-v2';
 const branch=independentBranch(existing,existing.nodes[2].id);
 const workspace={activeId:existing.id,projects:[legacy,existing,fresh,branch]};
 const restored=cleanWorkspace(parseWorkspace(JSON.stringify(workspace)));
 assert.deepEqual(restored.projects.map(p=>p.remotePathPolicy),[undefined,'project-directory-v2','project-directory-v3','project-directory-v3']);
 assert.throws(()=>parseWorkspace(JSON.stringify({...workspace,projects:[{...existing,remotePathPolicy:'unknown'}]})),/项目目录规则/);
});
