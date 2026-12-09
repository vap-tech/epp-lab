#!/usr/bin/env python3
"""Построение графиков из сохранённых JSON/CSV; сервер для этого не нужен."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

BLUE = '#2563eb'
ORANGE = '#d97706'
GREEN = '#059669'
RED = '#dc2626'
INK = '#17243b'
MUTED = '#64748b'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    root = args.directory
    out = root / 'charts'
    out.mkdir(exist_ok=True)
    results = json.loads((root / 'results.json').read_text())
    with (root / 'resources.csv').open() as f:
        resources = list(csv.DictReader(f))
    plt.rcParams.update({
        'font.family': 'DejaVu Sans', 'font.size': 10,
        'text.color': INK, 'axes.labelcolor': INK, 'axes.titleweight': 'bold',
        'axes.titlesize': 12, 'axes.edgecolor': '#cbd5e1',
        'xtick.color': MUTED, 'ytick.color': MUTED,
        'axes.spines.top': False, 'axes.spines.right': False,
        'figure.facecolor': '#f4f7fc', 'axes.facecolor': 'white',
        'legend.frameon': False, 'savefig.facecolor': '#f4f7fc',
        'svg.hashsalt': 'epp-lab-local-2026-12-09',
    })

    def series(suite, scenario):
        return sorted([r for r in results if r['suite'] == suite and r['scenario'] == scenario], key=lambda r: r['users'])

    def canvas(title, subtitle, n=2, height=5.8):
        fig, axes = plt.subplots(1, n, figsize=(13, height), squeeze=False)
        fig.suptitle(title, x=.065, y=.96, ha='left', fontsize=18, fontweight='bold')
        fig.text(.065, .875, subtitle, fontsize=10, color=MUTED)
        fig.subplots_adjust(left=.075, right=.97, top=.76, bottom=.22, wspace=.28)
        for ax in axes[0]:
            ax.grid(axis='y', color='#e2e8f0', linewidth=.7)
            ax.set_axisbelow(True)
        return fig, list(axes[0])

    def save(fig, name, footer):
        fig.text(.065, .055, footer, fontsize=9, color=MUTED)
        for extension in ['png', 'svg']:
            fig.savefig(out / f'{name}.{extension}', dpi=170, metadata={'Date': None} if extension == 'svg' else None)
        plt.close(fig)

    def line(ax, rows, key, label, color, marker='o', style='-'):
        ax.plot([r['users'] for r in rows], [r['total'][key] for r in rows],
                label=label, color=color, marker=marker, linestyle=style, lw=2, ms=6)

    def latency_cutoff(ax):
        ax.axhline(100, color=RED, linestyle='--', lw=1.2, label='Условная отсечка p95: 100 мс')

    read = series('main', 'read')
    repeat = series('extended', 'read')
    write = series('main', 'write')
    fig, (a, b) = canvas('EPP · где перестаёт расти производительность',
        'Постоянные сессии · команды без пауз · запись — полный цикл контакта и домена')
    line(a, read, 'rps', 'Чтение · основная серия', BLUE)
    line(a, repeat, 'rps', 'Чтение · повтор', BLUE, 's', '--')
    line(a, write, 'rps', 'Цикл записи', ORANGE)
    line(b, read, 'p95_ms', 'Чтение · основная серия', BLUE)
    line(b, repeat, 'p95_ms', 'Чтение · повтор', BLUE, 's', '--')
    line(b, write, 'p95_ms', 'Цикл записи', ORANGE)
    for ax in [a, b]:
        ax.axvspan(50, 75, color=ORANGE, alpha=.09)
        ax.set_xlabel('Активные EPP-клиенты')
        ax.set_xticks([1, 25, 50, 75, 100])
        ax.set_xlim(0, 105)
        ax.set_ylim(bottom=0)
        ax.legend(loc='upper left', fontsize=8)
    a.set_ylabel('Команд/с')
    b.set_ylabel('p95 команды, мс')
    latency_cutoff(b)
    b.legend(loc='upper left', fontsize=8)
    a.annotate('913 команд/с', xy=(50, repeat[0]['total']['rps']),
               xytext=(60, 1100), fontsize=9, arrowprops={'arrowstyle': '->', 'color': MUTED})
    a.set_ylim(0, 1200)
    b.set_ylim(0, 235)
    save(fig, 'epp-capacity', 'Полоса 50–75 клиентов — наблюдаемый перегиб. Отсечка 100 мс выбрана после теста; это не SLA.')

    api = series('api', 'api')
    fig, (a, b) = canvas('HTTPS API · пропускная способность и задержки',
        'Равная смесь четырёх GET-маршрутов · без пауз · вход выполнен до измерения')
    line(a, api, 'rps', 'Все четыре маршрута', BLUE)
    for x, y in [(r['users'], r['total']['rps']) for r in api]:
        a.annotate(f'{y:.0f}', (x, y), xytext=(0, 8), textcoords='offset points', ha='center', fontsize=9)
    a.set_ylabel('HTTP-запросов/с')
    a.set_ylim(0, 550)
    for path, label, color in [('/api/health', 'Health', MUTED), ('/api/contacts', 'Контакты', GREEN),
                                ('/api/domains', 'Домены', BLUE), ('/api/epp/transactions', 'Журнал транзакций', ORANGE)]:
        vals = [next(e['p95_ms'] for e in r['entries'] if e['name'] == path) for r in api]
        b.plot([r['users'] for r in api], vals, marker='o', label=label, color=color, lw=2)
    latency_cutoff(b)
    b.set_ylabel('p95 HTTP-запроса, мс')
    b.set_ylim(0, 195)
    b.legend(fontsize=8, loc='upper left')
    for ax in [a, b]:
        ax.set_xlabel('Одновременные HTTP-клиенты')
        ax.set_xticks([1, 5, 10, 25])
    save(fig, 'api-capacity', 'Отсечка p95 100 мс — ориентир после теста. Проверена смесь маршрутов, а не предел каждого отдельно.')

    churn = series('main', 'churn')
    entries = [next(e for e in r['entries'] if e['type'] == 'SESSION') for r in churn]
    fig, (a, b) = canvas('Сессии · цена нового подключения',
        'Полный цикл: TCP → mTLS → приветствие → login → logout · один регистратор')
    x = [r['users'] for r in churn]
    a.plot(x, [e['rps'] for e in entries], marker='o', lw=2, color=BLUE)
    for xx, e in zip(x, entries):
        a.annotate(f"{e['rps']:.1f}", (xx, e['rps']), xytext=(0, 8), textcoords='offset points', ha='center')
    for key, label, color in [('p50_ms', 'p50', GREEN), ('p95_ms', 'p95', BLUE), ('p99_ms', 'p99', ORANGE)]:
        b.plot(x, [e[key] for e in entries], marker='o', lw=2, color=color, label=label)
    a.set_ylabel('Завершённых сессий/с')
    a.set_ylim(0, 90)
    b.set_ylabel('Время полного цикла сессии, мс')
    b.set_ylim(bottom=0)
    b.legend()
    for ax in [a, b]:
        ax.set_xlabel('Одновременные клиенты')
        ax.set_xticks(x)
    save(fig, 'sessions', 'Для полной сессии отсечка команды 100 мс не применяется. 73 сессии/с — максимум проверенной серии.')

    start = float(resources[0]['time'])
    times = np.array([(float(r['time']) - start) / 60 for r in resources])
    rss = np.array([float(r['backend_rss_mb']) for r in resources])
    fig, (a, b) = plt.subplots(2, 1, figsize=(13, 8), sharex=True)
    fig.suptitle('Память · стабилизировалась, но RSS не вернулся к исходному',
                 x=.075, y=.96, ha='left', fontsize=16, fontweight='bold')
    fig.text(.075, .905, 'Секундные пробы одного процесса backend · измерение завершается до его остановки', color=MUTED)
    fig.subplots_adjust(left=.085, right=.97, top=.83, bottom=.14, hspace=.3)
    for ax in [a, b]:
        ax.grid(axis='y', color='#e2e8f0', linewidth=.7)
        ax.set_axisbelow(True)
        for suite, label, color in [('smoke', 'Контроль', '#cbd5e1'), ('main', 'EPP', '#bfdbfe'),
                                     ('api', 'API', '#fed7aa'), ('extended', 'Повтор / 200 сессий / 2 мин', '#a7f3d0')]:
            ts = [t for t, r in zip(times, resources) if r['suite'] == suite]
            ax.axvspan(min(ts), max(ts), color=color, alpha=.25)
            if ax == a:
                ax.text((min(ts)+max(ts))/2, 108, label, ha='center', fontsize=8, color=MUTED)
    a.plot(times, rss, color=BLUE, lw=1.6, label='RSS backend')
    a.axhline(89.02734375, color=MUTED, ls='--', lw=1, label='Начало основной серии: 89,03 МиБ')
    a.annotate('Конец: 93,87 МиБ\nВозврат к 89,03 МиБ не зафиксирован',
               xy=(times[-1],rss[-1]), xytext=(times[-1]-5.5, 40), fontsize=9,
               arrowprops={'arrowstyle':'->', 'color': MUTED})
    a.set_ylabel('RSS backend, МиБ')
    a.set_ylim(0, 118)
    a.legend(loc='lower left', fontsize=9)
    b.plot(times, [float(r['available_mb']) for r in resources], color=GREEN, lw=1.2, label='Доступная память хоста')
    b.plot(times, [float(r['swap_used_mb']) for r in resources], color=ORANGE, lw=1.2, label='Занято в swap')
    b.axhline(500, color=RED, ls='--', lw=1.2, label='Аварийная отсечка: доступно < 500 МиБ')
    b.set_ylim(0, 4700)
    b.set_xlabel('Минуты от начала измерений')
    b.set_ylabel('Память хоста, МиБ')
    b.legend(loc='lower left', fontsize=9)
    fig.text(.075,.045,'Во время двухминутной нагрузки RSS = 93,87 МиБ без роста. Освобождение памяти после остановки отдельно не измерялось.', fontsize=9, color=MUTED)
    for ext in ['png','svg']:
        fig.savefig(out/f'memory.{ext}',dpi=170, metadata={'Date':None} if ext=='svg' else None)
    plt.close(fig)

    fig, (a,b) = canvas('Ресурсы · генератор, приложение и БД на одном ноутбуке',
        '100% CPU процесса = одно логическое ядро · всего 4 логических CPU', height=6)
    for key, label, color in [('backend_cpu_pct','Backend',BLUE), ('postgres_cpu_pct','PostgreSQL',ORANGE), ('generator_cpu_pct','Генератор',GREEN)]:
        a.plot(times,[float(r[key]) for r in resources],color=color,lw=1,alpha=.85,label=label)
    a.axhline(400,color=MUTED,ls='--',lw=1,label='4 логических CPU: 400%')
    a.set_ylabel('CPU процесса / группы процессов, %')
    a.set_xlabel('Минуты от начала измерений')
    a.set_ylim(0,430)
    a.legend(fontsize=8,loc='upper left')
    b.plot(times,[float(r['host_cpu_pct']) for r in resources],color=BLUE,lw=1)
    b.axhline(100,color=RED,ls='--',lw=1,label='Все CPU хоста заняты: 100%')
    b.set_ylabel('Общая загрузка CPU хоста, %')
    b.set_xlabel('Минуты от начала измерений')
    b.set_ylim(0,112)
    b.legend(fontsize=8,loc='upper left')
    save(fig,'cpu','В общую загрузку входят и обычные процессы ноутбука. Пики CPU не доказывают причину ограничения без профилирования.')

    probes=json.loads((root/'tcp-probe.json').read_text())
    fig, (a,) = canvas('TCP · почему одиночная команда занимает около 45 мс',
        'Отдельная диагностическая проба · 30 domain:check на режим + 3 прогревочных запроса',n=1)
    labels=['Обычный клиент','TCP_NODELAY\nна клиенте','TCP_QUICKACK\nпосле заголовка','Обычный клиент\nповтор']
    means=[r['mean_ms'] for r in probes]
    bars=a.bar(labels,means,color=[BLUE,BLUE,GREEN,BLUE],width=.55)
    for bar, val in zip(bars,means):
        a.text(bar.get_x()+bar.get_width()/2,val+1,f'{val:.2f} мс',ha='center',fontweight='bold')
    a.set_ylabel('Средняя задержка команды, мс')
    a.set_ylim(0,58)
    save(fig,'tcp-diagnostic','Снижение задержки в 7,5 раза — диагностический эффект ACK на клиенте. Сервер не изменён; основной тест шёл без QUICKACK.')
    # Matplotlib оставляет пробелы в конце строк SVG; нормализуем для Git.
    for svg in out.glob('*.svg'):
        svg.write_text('\n'.join(line.rstrip() for line in svg.read_text().splitlines()) + '\n')
    print(f'Готово: {out} (6 графиков, PNG + SVG)')


if __name__ == '__main__':
    main()
