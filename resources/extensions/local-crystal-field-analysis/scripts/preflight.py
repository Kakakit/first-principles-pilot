import json
import sys


def inspect(request):
    options=request['options']
    analysis=options.get('analysis')
    if analysis=='occupation':
        reason='读取 OUTCAR 最后完整电子步的 d 占据矩阵，支持共线双自旋及 SOC / 非共线，需 LDAUPRINT 输出。'
    elif analysis=='pdos':
        if options.get('local_pdos') and not options.get('polyhedron_types'):
            return dict(status='NOT_APPLICABLE',reason='局域轴 PDOS 需填写多面体，例如 CrO6。也可关闭局域轴，查看 DOSCAR 全局谱。')
        reason='读取完整网格 LOCPROJ 的能量和复投影，旋转到局域轴。EIGENVAL 仅用于核验。' if options.get('local_pdos') else '使用 DOSCAR 全局投影谱，重心相对费米能。'
    else:
        reason='读取 Wannier H(0) 并保留 WF 编号。'
        if options.get('wf_character'):reason+='成分由同一模型的投影和变换矩阵核对，缺少矩阵时只展示能级。'
    return dict(status='BASIC',reason=reason+'运行时核对完整文件。')


if __name__=='__main__':
    print(json.dumps(inspect(json.load(sys.stdin)),ensure_ascii=False))
