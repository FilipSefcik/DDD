import glob
import io
import os
import re
import sys

import matplotlib
matplotlib.use('Agg')  # no display needed, we only save images
import matplotlib.pyplot as plt
import pandas as pd

CALC_TIME_RE = re.compile(r'Time of calculation:\s*([-+\d.eE]+)', re.IGNORECASE)
TOTAL_TIME_RE = re.compile(r'(?<!of calculation)\bTime:\s*([-+\d.eE]+)')
SECTION_RE = r'=={name}==(.*?)(?:==[A-Z]+==|\Z)'


def _last_match_float(pattern, text):
    matches = pattern.findall(text)
    return float(matches[-1]) if matches else None


def section_times(content, names):
    """Extract total Time and calculation time inside ==NAME== (last occurrence if multiple)."""
    if isinstance(names, str):
        names = [names]
    for name in names:
        m = re.search(SECTION_RE.format(name=re.escape(name)), content, re.DOTALL)
        if m:
            block = m.group(1)
            total_t = _last_match_float(TOTAL_TIME_RE, block)
            calc_t = _last_match_float(CALC_TIME_RE, block)
            if total_t is not None or calc_t is not None:
                return total_t, calc_t
    return None, None


def parse_times(output_dir):
    rows = []
    for path in glob.glob(os.path.join(output_dir, 'script_output_ISMVL_*.txt')):
        exp_id = int(re.search(r'_(\d+)\.txt$', path).group(1))
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        dec_time, dec_calc = section_times(content, ['DECOMPOSED'])
        merged_time, merged_calc = section_times(content, ['MERGED', 'MERGING'])
        rows.append({
            'Experiment': exp_id,
            'Decomposed': dec_time,
            'Decomposed Calc [s]': dec_calc,
            'Merged': merged_time,
            'Merged Calc [s]': merged_calc,
        })
    cols = ['Experiment', 'Decomposed', 'Decomposed Calc [s]', 'Merged', 'Merged Calc [s]']
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows).sort_values('Experiment').reset_index(drop=True)


def parse_stats(stats_file):
    tree_params = ''
    entries_list = []
    if stats_file and os.path.exists(stats_file):
        with open(stats_file, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        m = re.search(r'generator:?\s*([\d\s]+?)\s+\d{5,}', content)
        if m:
            tree_params = m.group(1).strip()
        entries = re.findall(
            r'experiment number (\d+).*?Seed:\s*(\d+).*?modules:\s*(\d+).*?variables:\s*(\d+)',
            content, re.DOTALL | re.I)
        for eid, seed, mods, vars_ in entries:
            entries_list.append({
                'Experiment': int(eid),
                'Seed': int(seed),
                'Modules': int(mods),
                'Variables': int(vars_),
            })
    df = pd.DataFrame(entries_list, columns=['Experiment', 'Seed', 'Modules', 'Variables'])
    return df, tree_params


def make_bar_chart(mean_dec, mean_merged, n, title, ylabel='Computation time [s]'):
    fig, ax = plt.subplots(figsize=(5, 4))
    labels = ['Decomposed', 'Merged']
    values = [mean_dec, mean_merged]
    bars = ax.bar(labels, values, color=['#4C72B0', '#DD8452'], width=0.5)
    for bar, val in zip(bars, values):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f'{val:.4g} s',
            ha='center',
            va='bottom',
        )
    ax.set_ylabel(ylabel)
    ax.set_title(f'{title} ({n} experiments)')
    ax.grid(axis='y', linestyle='--', alpha=0.6)
    ax.set_axisbelow(True)
    upper = max(values) * 1.15 if max(values) > 0 else 1.0
    ax.set_ylim(0, upper)

    buf = io.BytesIO()
    fig.savefig(buf, format='png', bbox_inches='tight')
    plt.close(fig)
    buf.seek(0)
    return buf


def generate_final_report(output_dir, stats_file, output_excel):
    df_times = parse_times(output_dir)
    df_stats, tree_params = parse_stats(stats_file)

    if df_times.empty:
        print("Error: no experiment outputs found.")
        return

    df = df_times.merge(df_stats, how='left', on='Experiment')
    df = df[[
        'Experiment', 'Seed', 'Modules', 'Variables',
        'Decomposed', 'Decomposed Calc [s]', 'Merged', 'Merged Calc [s]',
    ]]

    required_cols = ['Decomposed', 'Decomposed Calc [s]', 'Merged', 'Merged Calc [s]']
    valid = df.dropna(subset=required_cols)
    missing = len(df) - len(valid)
    if missing:
        print(f"Warning: {missing} experiment(s) have a missing time and are excluded from averages.")
    if valid.empty:
        print("Error: no experiment has complete decomposed and merged times.")
        return

    mean_dec = valid['Decomposed'].mean()
    mean_merged = valid['Merged'].mean()
    mean_dec_calc = valid['Decomposed Calc [s]'].mean()
    mean_merged_calc = valid['Merged Calc [s]'].mean()

    avg_row = {
        'Experiment': 'Average',
        'Seed': '',
        'Modules': valid['Modules'].mean(),
        'Variables': valid['Variables'].mean(),
        'Decomposed': mean_dec,
        'Decomposed Calc [s]': mean_dec_calc,
        'Merged': mean_merged,
        'Merged Calc [s]': mean_merged_calc,
    }
    df_out = pd.concat([df, pd.DataFrame([avg_row])], ignore_index=True)

    csv_path = os.path.splitext(output_excel)[0] + '.csv'
    df_out.to_csv(csv_path, index=False)

    summary = pd.DataFrame({
        'Metric': ['Mean [s]', 'Std dev [s]', 'Min [s]', 'Max [s]'],
        'Decomposed': [
            mean_dec, valid['Decomposed'].std(), valid['Decomposed'].min(), valid['Decomposed'].max()
        ],
        'Decomposed Calc [s]': [
            mean_dec_calc,
            valid['Decomposed Calc [s]'].std(),
            valid['Decomposed Calc [s]'].min(),
            valid['Decomposed Calc [s]'].max(),
        ],
        'Merged': [
            mean_merged, valid['Merged'].std(), valid['Merged'].min(), valid['Merged'].max()
        ],
        'Merged Calc [s]': [
            mean_merged_calc,
            valid['Merged Calc [s]'].std(),
            valid['Merged Calc [s]'].min(),
            valid['Merged Calc [s]'].max(),
        ],
    })

    speedup = (mean_dec / mean_merged) if mean_merged else None
    calc_speedup = (mean_dec_calc / mean_merged_calc) if mean_merged_calc else None

    with pd.ExcelWriter(output_excel, engine='xlsxwriter') as writer:
        df_out.to_excel(writer, sheet_name='Results', index=False)

        ws = writer.book.add_worksheet('Summary')
        writer.sheets['Summary'] = ws
        ws.write(0, 0, 'Generator parameters (depth min_sons max_sons min_slots max_slots states)')
        ws.write(1, 0, tree_params)
        ws.write(3, 0, f'Experiments used: {len(valid)}')
        summary.to_excel(writer, sheet_name='Summary', startrow=5, index=False)
        ws.write(11, 0, 'Speedup (Decomposed / Merged), >1 means merged is faster')
        ws.write(11, 1, speedup if speedup is not None else 'N/A')
        ws.write(12, 0, 'Calc Speedup (Decomposed Calc / Merged Calc), >1 means merged is faster')
        ws.write(12, 1, calc_speedup if calc_speedup is not None else 'N/A')

        ws.insert_image(
            'G2',
            'average_times.png',
            {'image_data': make_bar_chart(
                mean_dec, mean_merged, len(valid), 'Average total time', 'Total time [s]'
            )},
        )
        ws.insert_image(
            'G22',
            'average_calc_times.png',
            {'image_data': make_bar_chart(
                mean_dec_calc, mean_merged_calc, len(valid), 'Average calculation time', 'Calculation time [s]'
            )},
        )

    print(f"Report created: {output_excel} (+ {csv_path})")
    print(f"Mean decomposed: {mean_dec:.6g} s (calc: {mean_dec_calc:.6g} s) | "
          f"mean merged: {mean_merged:.6g} s (calc: {mean_merged_calc:.6g} s)")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Usage: python3 time_parser.py <output_dir> <stats_file> <excel_name>")
    else:
        generate_final_report(sys.argv[1], sys.argv[2], sys.argv[3])