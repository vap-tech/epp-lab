#!/usr/bin/env python3
"""График внешнего watchdog из сохранённых данных ограниченного прогона."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    args=parser.parse_args()
    root=args.directory
    meta=json.loads((root/'metadata.json').read_text())
    rows=[json.loads(line) for line in (root/'host-samples.jsonl').read_text().splitlines()]
    times=[(r['time']-rows[0]['time'])/60 for r in rows]
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,
        'figure.facecolor':'#f4f7fc','axes.facecolor':'white','savefig.facecolor':'#f4f7fc',
        'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#cbd5e1',
        'text.color':'#17243b','axes.labelcolor':'#17243b','legend.frameon':False,
        'svg.hashsalt':'epp-bounded-stress-2026-12-09'})
    fig,(a,b)=plt.subplots(1,2,figsize=(13,5.8),sharex=True)
    fig.suptitle('Ограниченный стресс · остановка по защите ноутбука',x=.065,y=.96,ha='left',fontsize=17,fontweight='bold')
    fig.text(.065,.87,'100 команд/с — завершено · ступень 200 команд/с прервана · это не найденный предел сервиса',color='#64748b')
    fig.subplots_adjust(left=.075,right=.97,top=.76,bottom=.22,wspace=.3)
    a.plot(times,[r['io_psi']['full']['avg10'] for r in rows],color='#2563eb',lw=2,label='I/O PSI full · avg10')
    cutoff=meta['io_psi_full_avg10_abort']
    a.axhline(cutoff,color='#dc2626',ls='--',lw=1.2,label=f'Отсечка: {cutoff:.2f}% · 3 пробы подряд')
    a.set_ylabel('Время полного I/O-ожидания, %')
    a.set_ylim(0,30)
    a.legend(fontsize=8,loc='lower left')
    b.plot(times,[r['available_mib'] for r in rows],color='#059669',lw=2,label='Доступная память хоста')
    b.axhline(1024,color='#dc2626',ls='--',lw=1.2,label='Аварийный резерв: 1 ГиБ')
    b.set_ylabel('Доступная память, МиБ')
    b.set_ylim(0,4000)
    b.legend(fontsize=8,loc='lower left')
    for ax in [a,b]:
        ax.grid(axis='y',color='#e2e8f0',lw=.7);ax.set_axisbelow(True)
        ax.set_xlabel('Минуты от первой пробы watchdog')
        for rate,color in [(100,'#a7f3d0'),(200,'#fed7aa')]:
            ts=[t for t,r in zip(times,rows) if r['phase'].endswith(f':load:{rate}')]
            if ts:
                ax.axvspan(min(ts),max(ts),color=color,alpha=.25)
    fig.text(.065,.055,'PSI — ожидание I/O, а не процент загрузки диска. Показатель включает влияние квот; I/O-давление было и до теста.',fontsize=9,color='#64748b')
    out=root/'charts';out.mkdir(exist_ok=True)
    for ext in ['png','svg']:
        fig.savefig(out/f'watchdog.{ext}',dpi=170,metadata={'Date':None} if ext=='svg' else None)
    plt.close(fig)
    p=out/'watchdog.svg';p.write_text('\n'.join(line.rstrip() for line in p.read_text().splitlines())+'\n')
    print(out)


if __name__=='__main__':
    main()
