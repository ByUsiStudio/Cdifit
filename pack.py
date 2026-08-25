#!/usr/bin/env python3
"""
根据 artifacts.json 自动打包 Cloudreve 二进制文件
用法: python pack.py
"""

import json
import tarfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from rich.console import Console
from rich.progress import BarColumn, Progress, TextColumn, TimeRemainingColumn
from rich.table import Table

console = Console()


def parse_arch(goarch: str, goarm: str) -> str:
    """根据 goarch 和 goarm 生成统一的架构字符串"""
    if goarch == "amd64":
        return "amd64"
    if goarch == "arm64":
        return "arm64"
    if goarch == "arm":
        return f"arm_{goarm}" if goarm else "arm"
    if goarch == "386":
        return "386"
    if goarch == "loong64":
        return "loong64"
    return goarch


def get_artifacts(json_path: Path) -> List[Dict]:
    """从 artifacts.json 读取构件列表，过滤出 cloudreve 二进制"""
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        console.print(f"[red]错误: 找不到 {json_path}[/red]")
        return []
    except json.JSONDecodeError:
        console.print(f"[red]错误: {json_path} 不是有效的 JSON[/red]")
        return []

    if isinstance(data, list):
        artifacts = data
    elif isinstance(data, dict) and "artifacts" in data:
        artifacts = data["artifacts"]
    else:
        console.print("[red]未知的 artifacts.json 结构[/red]")
        return []

    # 只保留名为 cloudreve 的构件（可能有 cloudreve.exe）
    return [a for a in artifacts if a.get("name") in ("cloudreve", "cloudreve.exe")]


def pack_artifact(artifact: Dict, base_dir: Path, output_dir: Path) -> Optional[Path]:
    """为单个构件打包，返回生成的压缩包路径"""
    goos = artifact.get("goos")
    goarch = artifact.get("goarch")
    goarm = artifact.get("goarm", "")
    path_str = artifact.get("path")

    if not all([goos, goarch, path_str]):
        console.print(f"[yellow]跳过不完整的构件: {artifact}[/yellow]")
        return None

    # 修正路径：如果以 "dist/" 开头，则去掉前缀（因为 base_dir 本身就是 dist）
    if path_str.startswith("dist/"):
        rel_path = path_str[5:]  # 去掉 "dist/"
    else:
        rel_path = path_str

    src_path = base_dir / rel_path
    if not src_path.exists():
        # 尝试直接使用原始路径（可能脚本在项目根目录运行）
        src_path = Path(path_str)
        if not src_path.exists():
            console.print(f"[yellow]跳过不存在的文件: {src_path}[/yellow]")
            return None

    arch = parse_arch(goarch, goarm)
    base_name = f"cloudreve_{goos}_{arch}"

    if goos == "windows":
        ext = ".zip"
        archive_path = output_dir / f"{base_name}{ext}"
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(src_path, arcname=src_path.name)
    else:
        ext = ".tar.gz"
        archive_path = output_dir / f"{base_name}{ext}"
        with tarfile.open(archive_path, "w:gz") as tf:
            # 设置可执行权限 (0o755)，并返回修改后的 TarInfo 对象
            def set_executable(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
                tarinfo.mode = tarinfo.mode | 0o755
                return tarinfo

            tf.add(src_path, arcname=src_path.name, filter=set_executable)

    return archive_path


def main():
    console.rule("[bold cyan]Cloudreve 打包工具[/bold cyan]")

    script_dir = Path(__file__).parent          # 脚本所在目录，即 dist
    artifacts_path = script_dir / "artifacts.json"
    output_dir = script_dir / "archives"
    output_dir.mkdir(exist_ok=True)

    artifacts = get_artifacts(artifacts_path)
    if not artifacts:
        console.print("[yellow]没有找到可打包的构件，尝试扫描目录...[/yellow]")
        # 可在此扩展目录扫描逻辑（非必须）
        return

    console.print(f"找到 [bold]{len(artifacts)}[/bold] 个构件")

    # 使用 rich 进度条
    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("打包中...", total=len(artifacts))

        success_count = 0
        fail_count = 0
        results = []

        for artifact in artifacts:
            pkg_path = pack_artifact(artifact, script_dir, output_dir)
            if pkg_path:
                results.append(pkg_path)
                success_count += 1
            else:
                fail_count += 1
            progress.advance(task)

    # 打印汇总表格
    if results:
        table = Table(title="打包结果")
        table.add_column("序号", style="cyan")
        table.add_column("压缩包", style="green")
        for i, p in enumerate(results, 1):
            table.add_row(str(i), p.name)
        console.print(table)
    else:
        console.print("[yellow]未生成任何压缩包[/yellow]")

    console.print(f"[green]成功: {success_count}[/green]  [red]失败: {fail_count}[/red]")
    console.print(f"输出目录: [bold]{output_dir}[/bold]")


if __name__ == "__main__":
    main()