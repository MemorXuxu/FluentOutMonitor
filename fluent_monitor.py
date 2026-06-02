"""
Fluent Out 文件解析模块
功能：
1. 解析 ASCII 格式的 Fluent monitor 输出文件
2. 提取文件名、物理变量名、数据列
3. 校验变量个数与列数是否一致
"""

import re
import os
from datetime import datetime


def parse_fluent_out(filepath: str, verbose: bool = True):
    """
    解析 Fluent .out / .txt 监控文件

    Args:
        filepath: 文件路径
        verbose: 是否输出详细信息到 console

    Returns:
        dict: {
            "filename":       str,        # 第1行中提取的文件名
            "variables":      list[str],  # 物理变量名列表
            "data_rows":      list[list[float]],  # 数据行（已转换为浮点数）
            "raw_line4_plus": list[str],  # 第4行起的原始行（供后续使用）
            "column_count":   int,        # 数据列数
            "row_count":      int,        # 数据行数
            "valid":          bool,       # 校验是否通过
        }
    """
    if verbose:
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 开始解析文件")
        print(f"  文件路径: {os.path.abspath(filepath)}")
        print(f"  文件大小: {os.path.getsize(filepath)} 字节")
        print(f"  读取时间: {datetime.now().isoformat()}")
        print("-" * 60)

    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    # ---- 第1行：文件名 ----
    line1 = lines[0].strip()
    filename = line1.strip('"').strip("'").strip()
    if verbose:
        print(f"[第1行] 文件名: {filename}")

    # ---- 第2行：忽略 ----
    line2 = lines[1].strip()
    if verbose:
        print(f"[第2行] 忽略行 (内容): {line2}")

    # ---- 第3行：物理变量名 ----
    line3 = lines[2].strip()
    # 去掉外层括号（如果有）
    if line3.startswith("(") and line3.endswith(")"):
        line3 = line3[1:-1].strip()

    # 用正则提取所有被双引号包裹的变量名
    # 变量名内部可能包含括号，所以不能用简单的 split
    variable_pattern = re.findall(r'"([^"]*)"', line3)
    variables = variable_pattern

    if verbose:
        print(f"[第3行] 物理变量个数: {len(variables)}")
        for i, var in enumerate(variables, 1):
            print(f"  [{i:02d}] {var}")

    # ---- 第4行起：数据行 ----
    raw_data_lines = [ln.strip() for ln in lines[3:] if ln.strip()]
    data_rows = []

    for idx, raw in enumerate(raw_data_lines):
        parts = raw.split()
        try:
            row = [float(x) for x in parts]
            data_rows.append(row)
        except ValueError as e:
            if verbose:
                print(f"[警告] 第{idx+4}行解析失败: {e} -> {raw}")

    col_count = len(data_rows[0]) if data_rows else 0
    row_count = len(data_rows)

    if verbose:
        print(f"[数据] 数据行数: {row_count}")
        print(f"[数据] 列数: {col_count}")
        print(f"[数据] 首行预览: {data_rows[0][:5]}...")
        print(f"[数据] 末行预览: {data_rows[-1][:5]}...")

    # ---- 校验：变量数 == 列数？ ----
    var_count = len(variables)
    valid = (var_count == col_count)
    if verbose:
        print("-" * 60)
        if valid:
            print(f"[校验通过] 变量数 ({var_count}) == 列数 ({col_count}) [OK]")
        else:
            print(f"[校验失败] 变量数 ({var_count}) != 列数 ({col_count}) [FAIL]")

    return {
        "filename": filename,
        "variables": variables,
        "data_rows": data_rows,
        "raw_line4_plus": raw_data_lines,
        "column_count": col_count,
        "row_count": row_count,
        "valid": valid,
    }


# ============================================================
# 定位关键列: Time Step / flow-time
# ============================================================
def find_time_step_col(variables: list[str], row_count: int, verbose: bool = True):
    """
    查找 "Time Step" 在变量列表中的列索引（从0开始）

    Args:
        variables: 物理变量名列表
        row_count: 数据行数（当找不到时作为 fallback）
        verbose: 是否输出信息

    Returns:
        dict: {
            "found":       bool,  # 是否找到
            "col_index":   int,   # 列索引（找到时为列号，未找到时为 row_count）
            "description": str,
        }
    """
    try:
        idx = variables.index("Time Step")
        if verbose:
            print(f"[Time Step] 找到 -> 列索引: {idx} (第{idx+1}列)")
        return {"found": True, "col_index": idx, "description": f"第{idx+1}列"}
    except ValueError:
        if verbose:
            print(f"[Time Step] 未找到 -> 将使用 row_count ({row_count}) 作为 x 轴")
        return {"found": False, "col_index": row_count, "description": f"row_count={row_count}"}


def find_flow_time_col(variables: list[str], row_count: int, verbose: bool = True):
    """
    查找 "flow-time" 在变量列表中的列索引（从0开始）

    Args:
        variables: 物理变量名列表
        row_count: 数据行数（当找不到时作为 fallback）
        verbose: 是否输出信息

    Returns:
        dict: {
            "found":       bool,  # 是否找到
            "col_index":   int,   # 列索引（找到时为列号，未找到时为 row_count）
            "description": str,
        }
    """
    try:
        idx = variables.index("flow-time")
        if verbose:
            print(f"[flow-time] 找到 -> 列索引: {idx} (第{idx+1}列)")
        return {"found": True, "col_index": idx, "description": f"第{idx+1}列"}
    except ValueError:
        if verbose:
            print(f"[flow-time] 未找到 -> 将使用 row_count ({row_count}) 作为 x 轴")
        return {"found": False, "col_index": row_count, "description": f"row_count={row_count}"}


# ============================================================
# 选择 X 轴变量
# ============================================================
def select_x_column(result: dict, verbose: bool = True):
    """
    选择 X 轴变量（优先从 Time Step / flow-time 中选）
    - 两者都有：提示用户输入 1 或 2 选择
    - 仅有一个：自动选择
    - 都没有：使用行号 (1, 2, 3, ...)

    Args:
        result: parse_fluent_out 的返回值
        verbose: 是否输出信息

    Returns:
        dict: {
            "found":       bool,  # 是否有 Time Step / flow-time
            "col_index":   int | None,  # 找到时的列索引（0-based），未找到为 None
            "var_name":    str,   # 变量名或 "row_index"
            "x_type":      str,   # "variable" 或 "row_index"
        }
    """
    variables = result["variables"]
    row_count = result["row_count"]
    ts = find_time_step_col(variables, row_count, verbose=False)
    ft = find_flow_time_col(variables, row_count, verbose=False)

    candidates = []
    if ts["found"]:
        candidates.append(("Time Step", ts["col_index"]))
    if ft["found"]:
        candidates.append(("flow-time", ft["col_index"]))

    if verbose:
        print("\n" + "=" * 60)
        print("选择 X 轴变量:")
        print("-" * 60)

    if len(candidates) == 0:
        if verbose:
            print("  未找到 Time Step / flow-time，将使用行序号 (1,2,3...) 作为 X 轴")
        return {"found": False, "col_index": None, "var_name": "row_index", "x_type": "row_index"}

    if len(candidates) == 1:
        name, idx = candidates[0]
        if verbose:
            print(f"  仅找到 [{name}]，自动选择 -> 列{idx}")
        return {"found": True, "col_index": idx, "var_name": name, "x_type": "variable"}

    # 两个都有，让用户选
    if verbose:
        print(f"  [1] Time Step   (列{ts['col_index']})")
        print(f"  [2] flow-time   (列{ft['col_index']})")
        print("-" * 60)

    while True:
        choice = input("请选择 X 轴变量 (1=Time Step, 2=flow-time): ").strip()
        if choice == "1":
            if verbose:
                print(f"  已选择: Time Step (列{ts['col_index']})")
            return {"found": True, "col_index": ts["col_index"], "var_name": "Time Step", "x_type": "variable"}
        elif choice == "2":
            if verbose:
                print(f"  已选择: flow-time (列{ft['col_index']})")
            return {"found": True, "col_index": ft["col_index"], "var_name": "flow-time", "x_type": "variable"}
        else:
            print("  [输入错误] 请输入 1 或 2")


# ============================================================
# 选择要绘图的 Y 轴列（排除 Time Step / flow-time）
# ============================================================
def select_plot_columns(result: dict, verbose: bool = True):
    """
    排除 Time Step 和 flow-time 后，列出剩余物理量供用户选择 Y 轴列。
    - 仅剩1列：自动选择
    - 多列：交互式提示用户输入列号（逗号分隔）

    Args:
        result: parse_fluent_out 的返回值
        verbose: 是否输出信息

    Returns:
        list[int]: 用户选择的列索引列表（0-based，对应 data_rows 中的列）
    """
    variables = result["variables"]
    row_count = result["row_count"]

    # 找出 Time Step / flow-time 的索引
    ts = find_time_step_col(variables, row_count, verbose=False)
    ft = find_flow_time_col(variables, row_count, verbose=False)

    # 需要排除的列索引（只有 found=True 的时候才算真实的列索引）
    exclude_indices = set()
    if ts["found"]:
        exclude_indices.add(ts["col_index"])
    if ft["found"]:
        exclude_indices.add(ft["col_index"])

    # 构建可选列列表
    available = []  # [(原始列索引, 变量名), ...]
    for col_idx, var_name in enumerate(variables):
        if col_idx not in exclude_indices:
            available.append((col_idx, var_name))

    if verbose:
        print("\n" + "=" * 60)
        print("可绘图的物理量（已排除 Time Step / flow-time）:")
        print("-" * 60)

    if len(available) == 0:
        if verbose:
            print("  [警告] 没有可绘图的列！请检查文件内容。")
        return []

    if len(available) == 1:
        col_idx, var_name = available[0]
        if verbose:
            print(f"  仅剩 1 列，自动选择: [{col_idx}] {var_name}")
        return [col_idx]

    # 多列：列出供用户选择
    if verbose:
        for i, (col_idx, var_name) in enumerate(available, 1):
            print(f"  [{i:02d}] 列{col_idx} -> {var_name}")
        print("-" * 60)
        print("  输入示例: 2,3   （选择第2和第3个变量）")
        print("            all   （选择全部）")
        print("-" * 60)

    while True:
        user_input = input("请选择要绘图的变量序号（逗号分隔，或输入 all）: ").strip()

        if user_input.lower() == "all":
            selected = [col_idx for col_idx, _ in available]
            if verbose:
                print(f"  已选择全部 {len(selected)} 列")
            return selected

        try:
            # 解析 "2,3" -> [1, 2] -> 转换为原始列索引
            parts = [x.strip() for x in user_input.split(",") if x.strip()]
            indices_1based = [int(p) for p in parts]
            # 校验范围
            for i in indices_1based:
                if i < 1 or i > len(available):
                    raise ValueError(f"序号 {i} 超出范围 (1~{len(available)})")
            # 转换为原始列索引
            selected = [available[i - 1][0] for i in indices_1based]

            if verbose:
                names = [variables[col] for col in selected]
                print(f"  已选择: {names}")
            return selected

        except ValueError as e:
            print(f"  [输入错误] {e}，请重新输入。")


# ============================================================
# 调试入口
# ============================================================
if __name__ == "__main__":
    # 指定要解析的文件
    target_file = r"c:\Users\XUXUEPYC\Desktop\FluentOutMonitor\st-outp-rfile.txt"

    result = parse_fluent_out(target_file, verbose=True)

    print("\n" + "=" * 60)
    print("返回结果摘要:")
    print(f"  filename:      {result['filename']}")
    print(f"  variables:     {result['variables']}")
    print(f"  column_count:  {result['column_count']}")
    print(f"  row_count:     {result['row_count']}")
    print(f"  valid:         {result['valid']}")
    print("=" * 60)

    # ---- 测试关键列定位 ----
    print("\n" + "=" * 60)
    print("关键列定位结果:")
    print("-" * 40)
    ts_result = find_time_step_col(result["variables"], result["row_count"], verbose=True)
    ft_result = find_flow_time_col(result["variables"], result["row_count"], verbose=True)
    print("-" * 40)
    print(f"Time Step: {ts_result}")
    print(f"flow-time: {ft_result}")
    print("=" * 60)

    # ---- 测试 X 轴选择 ----
    x_result = select_x_column(result, verbose=True)
    print(f"\nX 轴结果: {x_result}")

    # ---- 测试 Y 列选择 ----
    selected_cols = select_plot_columns(result, verbose=True)
    print(f"\n最终选择的列索引: {selected_cols}")
