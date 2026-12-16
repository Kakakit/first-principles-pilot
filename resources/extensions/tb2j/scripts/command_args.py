"""One argument list for command preview and execution."""
def argv(checked,options,model_dir,prefixes,raw):
    import sys
    args=[sys.executable,'-m','TB2J.scripts.wann2J','--path',str(model_dir),'--posfile','POSCAR','--efermi',str(checked['efermi_ev']),'--kmesh']+[str(i) for i in options['kmesh']]
    if options.get('magnetic_elements'):args+=['--elements']+options['magnetic_elements']
    else:args+=['--index_magnetic_atoms']+[str(i) for i in options['magnetic_atoms']]
    if checked['mode']=='spinor':args+=['--spinor','--groupby',options['groupby'],'--prefix_spinor',prefixes[0]]
    else:args+=['--prefix_up',prefixes[0],'--prefix_down',prefixes[1]]
    for field,flag in [('emin_ev','--emin'),('emax_ev','--emax'),('nz','--nz'),('nproc','--np'),('rcut_angstrom','--rcut'),('description','--description')]:
        if options.get(field) is not None:args+=[flag,str(options[field])]
    if options.get('orb_decomposition'):args+=['--orb_decomposition']
    return args+['--output_path',str(raw)]
