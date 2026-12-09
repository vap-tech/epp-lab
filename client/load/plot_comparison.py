#!/usr/bin/env python3
"""Графики A/B из результатов compare.py, без повторного запуска нагрузки."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    root = args.directory
    charts = root / 'charts'
    charts.mkdir(exist_ok=True)
    results = {v:json.loads((root/v/'results.json').read_text()) for v in ['before','after']}
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,
        'figure.facecolor':'#f4f7fc','axes.facecolor':'white','savefig.facecolor':'#f4f7fc',
        'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#cbd5e1',
        'text.color':'#17243b','axes.labelcolor':'#17243b','legend.frameon':False,
        'svg.hashsalt':'epp-lab-ab-2026-12-09'})
    colors={'before':'#94a3b8','after':'#2563eb'}

    def canvas(title,subtitle):
        fig,axes=plt.subplots(1,2,figsize=(13,5.8))
        fig.suptitle(title,x=.065,y=.96,ha='left',fontsize=18,fontweight='bold')
        fig.text(.065,.87,subtitle,color='#64748b')
        fig.subplots_adjust(left=.075,right=.97,top=.76,bottom=.22,wspace=.27)
        for ax in axes:
            ax.grid(axis='y',color='#e2e8f0',lw=.7);ax.set_axisbelow(True)
        return fig,axes

    def save(fig,name,footer):
        fig.text(.065,.055,footer,fontsize=9,color='#64748b')
        for ext in ['png','svg']:
            fig.savefig(charts/f'{name}.{ext}',dpi=170,metadata={'Date':None} if ext=='svg' else None)
        plt.close(fig)

    fig,(a,b)=canvas('EPP · до и после устранения задержки отправки',
        'Две копии одной исходной БД · release · одинаковые сценарии · обычный клиент без QUICKACK')
    for variant,label in [('before','До'),('after','После')]:
        rows=[r for r in results[variant] if r['scenario']=='read']
        x=[r['users'] for r in rows]
        a.plot(x,[r['total']['rps'] for r in rows],marker='o',lw=2,color=colors[variant],label=label)
        b.plot(x,[r['total']['p95_ms'] for r in rows],marker='o',lw=2,color=colors[variant],label=label)
    for ax in [a,b]:
        ax.set_xlabel('Активные EPP-клиенты');ax.set_xticks([1,10,50]);ax.set_ylim(bottom=0);ax.legend()
    a.set_ylabel('Команд чтения/с')
    b.set_ylabel('p95 команды, мс')
    b.axhline(100,color='#dc2626',ls='--',lw=1,label='Условная отсечка: 100 мс')
    b.set_ylim(0, 115)
    b.legend(fontsize=9)
    save(fig,'epp-before-after','Прогрев и login исключены из интервала. При высокой нагрузке сохраняется насыщение стенда; прирост не обязан быть линейным.')

    fig,(a,b)=canvas('Журнал · быстрые страницы и отзывчивость при входах',
        'Слева — одна неизменная БД на новой сборке · справа — совокупность изменений TCP и парольной работы')
    counts=json.loads((root/'after/api-count.json').read_text())
    means=[np.mean([r['mean_ms'] for r in counts if r['mode']==mode]) for mode in ['exact','without_count']]
    bars=a.bar(['Точное количество\nCOUNT по умолчанию','Без COUNT\nрежим панели'],means,color=['#94a3b8','#2563eb'],width=.5)
    for bar,val in zip(bars,means):
        a.text(bar.get_x()+bar.get_width()/2,val+max(means)*.04,f'{val:.2f} мс',ha='center',fontweight='bold')
    a.set_ylim(0,max(means)*1.3);a.set_ylabel('Среднее время GET списка транзакций, мс')
    latencies=[]
    for variant in ['before','after']:
        row=next(r for r in results[variant] if r['scenario']=='churn_health')
        latencies.append(next(e['p95_ms'] for e in row['entries'] if e['type']=='GET' and e['name']=='/api/health'))
    bars=b.bar(['До','После'],latencies,color=['#94a3b8','#2563eb'],width=.5)
    for bar,val in zip(bars,latencies):
        b.text(bar.get_x()+bar.get_width()/2,val+max(latencies)*.04,f'{val:.0f} мс',ha='center',fontweight='bold')
    b.set_ylim(0,max(latencies)*1.3);b.set_ylabel('p95 HTTP health, мс')
    b.set_title('10 EPP-клиентов с переподключениями', fontsize=10, pad=10)
    save(fig,'api-before-after','COUNT: четыре чередующихся серии по 100 запросов. Изменения TCP и Argon2 в правом сравнении не изолированы друг от друга.')
    for svg in charts.glob('*.svg'):
        svg.write_text('\n'.join(line.rstrip() for line in svg.read_text().splitlines())+'\n')
    print(charts)


if __name__=='__main__':
    main()
