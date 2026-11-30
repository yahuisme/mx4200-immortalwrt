#!/usr/bin/env python3
"""Keep QSDK U-Boot partition fixups away from HomeWRK's MAC cells."""
from pathlib import Path
import re
import sys

ANCHOR = '&qpic_nand {\n\tstatus = "okay";\n'
GUARD = '''
	/* Absorb the bootloader's legacy partition fixup, preserving NVMEM. */
	partitions {
		status = "disabled";
	};
'''

QUOTED = r'"(?:\\.|[^"\\])*"'


def node_references(active, names):
    # Count reopenings and /delete-node/ statements, not phandle values or
    # mentions in strings. Reopenings need not start on a new line.
    return [m for m in re.finditer(QUOTED + rf'|(/delete-node/\s+)?&({names})\s*(\{{|;)', active)
            if m[2] and (m[1] or m[3] == '{')]


def properties(block, name):
    return [m[1].strip() for m in re.finditer(
        QUOTED + rf'|(?<![\w,.+?#-]){name}\s*=\s*((?:{QUOTED}|[^";])*)\s*;', block) if m[1] is not None]


def mask_comments(source):
    """Hide DTS comments, retaining quoted bytes and source offsets/newlines."""
    masked = list(source)
    index = 0
    quoted = False
    while index < len(source):
        if quoted:
            if source[index] == '\\':
                index += 2
                continue
            if source[index] == '"':
                quoted = False
        elif source[index] == '"':
            quoted = True
        elif source.startswith('//', index) or source.startswith('/*', index):
            if source.startswith('//', index):
                end = source.find('\n', index + 2)
                if end == -1:
                    end = len(source)
            else:
                end = source.find('*/', index + 2)
                if end == -1:
                    raise ValueError('HomeWRK DTS comment unterminated; review MAC protection')
                end += 2
            masked[index:end] = ['\n' if char == '\n' else ' ' for char in source[index:end]]
            index = end
            continue
        index += 1
    if quoted:
        raise ValueError('HomeWRK DTS string unterminated; review MAC protection')
    return ''.join(masked)


def prepare(root):
    paths = [Path(root) / name for name in (
        'target/linux/qualcommax/files/arch/arm64/boot/dts/qcom/ipq8174-homewrk.dts',
        'target/linux/qualcommax/dts/ipq8174-homewrk.dts',
    )]
    matches = [path for path in paths if path.exists()]
    if len(matches) != 1:
        raise ValueError('HomeWRK DTS missing or ambiguous; review MAC protection')
    path = matches[0]
    original = source = path.read_text()
    active = mask_comments(source)
    # Stable uses NSS data-plane nodes and does not yet declare HomeWRK MAC cells.
    # Preserve the same factory MAC mapping as the newer official device tree.
    if path == paths[0] and 'mac_address: mac_address {' not in active:
        partition = '\t\tpartitions {\n\t\t\tcompatible = "qcom,smem-part";\n\t\t};'
        cell = '''\t\tpartitions {
\t\t\tcompatible = "qcom,smem-part";

\t\t\tpartition-devinfo {
\t\t\t\tlabel = "devinfo";
\t\t\t\tread-only;

\t\t\t\tnvmem-layout {
\t\t\t\t\tcompatible = "ascii-eq-delim-env";

\t\t\t\t\tmac_address: mac_address {
\t\t\t\t\t\tcompatible = "mac-base";
\t\t\t\t\t\t#nvmem-cell-cells = <1>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};'''
        if active.count(partition) != 1 or 'nvmem-cells' in active:
            raise ValueError('HomeWRK stable MAC layout changed; review MAC protection')
        start = active.index(partition)
        source = source[:start] + cell + source[start + len(partition):]
        for port, label, increment in ((2, 'wan', 0), (3, 'lan3', 1), (4, 'lan2', 1), (5, 'lan1', 1)):
            active = mask_comments(source)
            block = (f'&dp{port} {{\n\tstatus = "okay";\n'
                     f'\tphy-handle = <&qca8075_{port - 1}>;\n\tlabel = "{label}";\n')
            if active.count(block) != 1:
                raise ValueError('HomeWRK stable Ethernet layout changed; review MAC protection')
            end = active.index(block) + len(block)
            source = (source[:end] + f'\tnvmem-cells = <&mac_address {increment}>;\n'
                      '\tnvmem-cell-names = "mac-address";\n' + source[end:])
    active = mask_comments(source)
    controller = node_references(active, 'qpic_nand')
    if len(controller) != 1 or controller[0][1] or not active.startswith(ANCHOR, controller[0].start()):
        raise ValueError('HomeWRK NAND controller changed; review MAC protection')
    anchor_end = controller[0].start() + len(ANCHOR)
    before_nand = active[anchor_end:].split('\n\tnand@0 {', 1)
    if len(before_nand) != 2:
        raise ValueError('HomeWRK NAND node changed; review MAC protection')
    guard, nand = before_nand
    if 'partitions {' in guard:
        if guard != mask_comments(GUARD):
            raise ValueError('HomeWRK partition protection changed; review upstream')
    elif guard:
        raise ValueError('HomeWRK partition layout changed; review MAC protection')
    # Match the direct partition child: NAND properties may contain quoted
    # braces, but a real opening or closing brace before partitions is drift.
    partition = re.match(rf'((?:[^"{{}}]|{QUOTED})*?)^\t\tpartitions\s*\{{\s*'
                         r'compatible = "qcom,smem-part";', nand, re.M)
    if partition is None:
        raise ValueError('HomeWRK partition layout changed; review MAC protection')
    # Linux probes available children of the controller. Inspect only the
    # real NAND's properties, not the intentionally disabled sibling guard.
    nand_props = partition[1]
    reg = properties(nand_props, 'reg')
    unsupported = QUOTED + r'|(/delete-property/\s+(?:status|reg)\s*;|(?<![\w,.+?#-])status\s*;)'
    if (properties(nand_props, 'status') not in ([], ['"okay"'], ['"ok"']) or
            len(reg) != 1 or not re.fullmatch(r'<\s*(?:0+|0[xX]0+)\s*>', reg[0]) or
            any(match[1] for match in re.finditer(unsupported, nand_props))):
        raise ValueError('HomeWRK NAND child changed; review MAC protection')
    # Existing cells are not enough: validate the complete factory mapping on
    # repeat preparation and newer layouts before accepting the NAND guard.
    cell_pattern = (r'\s*partition-devinfo\s*\{\s*label = "devinfo";\s*read-only;\s*'
                    r'nvmem-layout\s*\{\s*compatible = "ascii-eq-delim-env";\s*'
                    r'mac_address: mac_address\s*\{\s*compatible = "mac-base";\s*'
                    r'#nvmem-cell-cells = <1>;\s*\};\s*\};\s*\};')
    if (not re.match(cell_pattern, nand[partition.end():]) or node_references(active, 'mac_address') or
            active.count('mac_address: mac_address {') != 1):
        raise ValueError('HomeWRK factory MAC cell changed; review MAC protection')
    references = node_references(active, r'(?:dp|swport)[2-5]')
    prefix = 'dp' if any(m[2] == 'dp2' for m in references) else 'swport'
    for port, label, offset in ((2, 'wan', 0), (3, 'lan3', 1), (4, 'lan2', 1), (5, 'lan1', 1)):
        matches = [m for m in references if m[2].endswith(str(port))]
        block = (re.match(r'([^{}]*)\}\s*;', active[matches[0].end():])
                 if len(matches) == 1 and matches[0].groups() == (None, f'{prefix}{port}', '{') else None)
        status, phy = (['"okay"'], [f'<&qca8075_{port - 1}>']) if prefix == 'dp' else ([], [])
        if (block is None or '/delete-property/' in block[1] or
                properties(block[1], 'status') != status or properties(block[1], 'phy-handle') != phy or
                properties(block[1], 'label') != [f'"{label}"'] or
                properties(block[1], 'nvmem-cells') != [f'<&mac_address {offset}>'] or
                properties(block[1], 'nvmem-cell-names') != ['"mac-address"']):
            raise ValueError('HomeWRK Ethernet MAC mapping changed; review MAC protection')
    if not guard:
        source = source[:anchor_end] + GUARD + source[anchor_end:]
    if source != original:
        path.write_text(source)


if __name__ == '__main__':
    try:
        prepare(sys.argv[1])
    except (IndexError, OSError, ValueError) as error:
        sys.exit(f'ERROR: {error}')
