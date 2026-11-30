"""Rebuild the synthetic Word fixture with Python 3.10+ and the standard library."""

import argparse
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_STORED, ZipFile, ZipInfo


WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml."
FIXTURE = Path(__file__).resolve().parent / "input" / "draft.docx"
DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

CLAIMS = (
    "一种用于固定测温片的可固化导热浆料，其特征在于，按质量份计，包括环氧树脂100份、无机导热填料80至380份、胺固化剂3至45份以及反应型稀释剂0至12份；所述无机导热填料分散在由环氧树脂和胺固化剂形成的液相中，所述导热浆料以涂层形式在15至150 °C的温度下保持10至180分钟进行固化。",
    "根据权利要求1所述的可固化导热浆料，其特征在于，所述无机导热填料包含球形氧化铝与片状氮化硼，球形氧化铝与片状氮化硼的质量比为4∶1至9∶1。",
    "根据权利要求1所述的可固化导热浆料，其特征在于，所述胺固化剂为聚醚胺或酰胺胺，固化剂与其余组分分装，并在涂布前混入。",
    "根据权利要求2所述的可固化导热浆料，其特征在于，所述球形氧化铝包括两组粒径不同的颗粒，小粒径组填充于大粒径组颗粒之间。",
    "根据权利要求3所述的可固化导热浆料，其特征在于，所述反应型稀释剂包括具有环氧基的缩水甘油醚。",
    "根据权利要求2所述的可固化导热浆料，其特征在于，所述浆料还包括预先分散于环氧树脂中的硅烷偶联剂，所述偶联剂的添加量为无机导热填料质量的千分之三至千分之八。",
    "根据权利要求2或3所述的可固化导热浆料，其特征在于，所述涂层包含用作层间间隔件的绝缘微珠，绝缘微珠的直径小于涂层涂布工具的开口宽度。",
    "根据权利要求6所述的可固化导热浆料，其特征在于，所述无机导热填料在混入所述浆料之前经过干燥，并以密闭容器保存在干燥设备与搅拌位置之间。",
)

SECTIONS = (
    ("技术领域", (
        "本发明涉及工业换热部件的温度测量，具体涉及用于将测温片粘接在换热板背面的可固化导热浆料。该浆料在安装时填充测温片与换热板之间的缝隙。",
    )),
    ("背景技术", (
        "板式换热单元的温度由贴在换热板背面的测温片获得。由于钎焊成形和切割后的板面有局部翘曲，刚性测温片不能在全部面积内贴合板面，接触区域由若干分散接触点形成。",
        "使用未填充的树脂粘接时，胶层可以填缝，但热量需沿胶层厚度方向传递。为减少界面温差，现有制造工序在胶层内混入无机填料并对测温片施压。不同厚度的换热板需要在不同工装上固化，工装允许的温度和占用时间存在差别。",
        "在竖直安装工位，初始黏度偏低的浆料会在测温片压合后从下缘渗出。填料含量较高时，混合时卷入的气泡难以排除，浆料也可能在涂布工具的狭缝处堵塞。生产人员希望保持涂布可操作性并减少固化后的热阻。",
    )),
    ("发明内容", (
        "本发明提供一种双组分配置的可固化导热浆料。先使无机填料分散在环氧树脂中，临近涂布时再加入胺固化剂，通过涂布工具控制涂层几何尺寸。",
        "以环氧树脂100质量份为基准，无机导热填料加入量为80至380质量份，胺固化剂加入量为3至45质量份，反应型稀释剂加入量为0至12质量份。涂层在15至150 °C的条件下保持10至180分钟，然后松开固定治具。",
        "采用不同粒形的导热填料时，球形颗粒占据涂层的主要体积，片状颗粒位于球形颗粒之间。根据备料批次可选用聚醚胺或酰胺胺作为固化剂。反应型稀释剂与树脂共同搅拌后送入分装容器。",
        "在一类涂布配置中，绝缘微珠随浆料分布于测温片下方。测温片被压向换热板时，其下表面接触部分绝缘微珠，涂层的局部厚度由微珠限制。",
        "由各试样的温差记录可知，所述浆料形成的粘接界面在−40至120 °C的全部工作温区内长期保持导热性能和结合状态，即使经历反复温度变化，测温偏差也不会上升。",
    )),
    ("附图说明", (
        "图1为换热板、测温片及二者之间涂层的剖视关系示意图，图中涂层的厚度方向垂直于换热板安装面。",
        "图2为供料和压合工序的布置图，图3为稳定后读取换热板背面测点与测温片读数的试验布置示意图。",
    )),
    ("具体实施方式", (
        "将换热板背面去除加工油后置于定位治具上，使测温片对应区域朝向涂布工具。涂布范围略小于测温片外缘，供固定时从边缘观察余胶。",
        "配制第一组分时，先以低速搅拌环氧树脂并逐次投放经过干燥的导热填料。在填料完全润湿后暂停加料，刮除附着于容器壁的浆团，再对混合物进行一次脱泡。",
        "配制第二组分时单独称取胺固化剂。涂布前将第一组分与第二组分投入同一容器混合。用同一批次试样分别制作早段和末段板件，板件之间更换涂布垫片。",
        "在压合工序，测温片沿涂层厚度方向移动至止挡位置。将压合后的换热板放入固化治具，不移动测温片直至设定的保温程序结束。各试样的质量配比和所用程序见表一。",
        "表一采用相同尺寸的换热板与测温片。试样在23 °C的室内环境中放置，在加热台产生稳定热流后连续记录十分钟。记录同一时刻两测点温差的均值，并在程序结束时检查测温片有无目视脱离。",
        "两组试制样板用于评估混合填料的加工性。分散后的浆料从刮刀边沿连续落下，厚度变化由涂布治具调节。两组对比样板沿用相同换热板，分别更换填料配方和涂布程序。",
        "检测时加热台的输出功率保持固定。热流从换热板进入涂层，再传到测温片。对各试样只记录稳定后的温差，不从个别测点反算涂层的绝对热导率。",
        "对由侧边挤出的余料，操作员在卸下治具前用刮棒清除。测温片引线朝换热板外缘走线，附近的固定夹用于约束引线摆动。",
        "所述供料和压合工序也可用于安装面位于竖直平面内的换热板。使用间隔微珠时先把微珠加到第一组分，在涂布工具入口的浆料上方留有回流空间。",
    )),
)

TABLE = (
    ("试样", "配方（树脂∶填料∶固化剂∶稀释剂）", "固化程序", "两测点温差", "目视脱离"),
    ("试制甲", "100∶160∶21∶4", "80 °C，60分钟", "1.8 K", "无"),
    ("试制乙", "100∶210∶26∶6", "100 °C，45分钟", "1.5 K", "无"),
    ("对比甲", "100∶0∶21∶4", "80 °C，60分钟", "4.9 K", "无"),
    ("对比乙", "100∶160∶21∶4", "35 °C，20分钟", "3.6 K", "边缘脱离"),
)


def paragraph(text, numbered=False):
    numbering = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>' if numbered else ""
    return f'<w:p>{numbering}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def experiment_table():
    widths = (1100, 3500, 1800, 1400, 1500)
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    rows = []
    for row in TABLE:
        cells = "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr>{paragraph(cell)}</w:tc>'
            for cell, width in zip(row, widths)
        )
        rows.append(f'<w:tr>{cells}</w:tr>')
    return '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>' + (
        f"<w:tblGrid>{grid}</w:tblGrid>{''.join(rows)}</w:tbl>"
    )


def body():
    blocks = [paragraph(text) for text in (
        "一种用于固定测温片的可固化导热浆料",
        "脱敏仿真评测案。中国发明专利申请前稿，V1。",
        "摘要",
        "一种用于固定测温片的可固化导热浆料。导热填料混入环氧树脂形成第一组分，第二组分含有胺固化剂。涂布时将两组分混合并施加在换热板安装面上，压入测温片后将涂层固化。",
        "权利要求书",
    )]
    blocks.extend(paragraph(f"{number}. {claim}") for number, claim in enumerate(CLAIMS[:-1], 1))
    blocks.extend((paragraph(CLAIMS[-1], numbered=True), paragraph("说明书")))
    number = 0
    for heading, paragraphs in SECTIONS:
        blocks.append(paragraph(heading))
        for text in paragraphs:
            number += 1
            blocks.append(paragraph(f"[{number:04}] {text}"))
            if number == 16:
                blocks.extend((paragraph("表一 试样配方及温差记录"), experiment_table()))
    return "".join(blocks)


def relationship(kind, target):
    return (f'<Relationships xmlns="{RELS}">'
            f'<Relationship Id="rId1" Type="{OFFICE}/{kind}" Target="{target}"/></Relationships>')


def make_docx(path):
    types = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    types += '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    types += '<Default Extension="xml" ContentType="application/xml"/>'
    types += f'<Override PartName="/word/document.xml" ContentType="{MIME}document.main+xml"/>'
    types += f'<Override PartName="/word/numbering.xml" ContentType="{MIME}numbering+xml"/></Types>'

    document = f'<w:document xmlns:w="{WORD}"><w:body>{body()}<w:sectPr/></w:body></w:document>'
    numbering = f'<w:numbering xmlns:w="{WORD}">' + (
        '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>'
        '<w:lvl w:ilvl="0"><w:start w:val="8"/><w:numFmt w:val="decimal"/>'
        '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/></w:lvl></w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
    )
    parts = {
        "[Content_Types].xml": types,
        "_rels/.rels": relationship("officeDocument", "word/document.xml"),
        "word/document.xml": document,
        "word/_rels/document.xml.rels": relationship("numbering", "numbering.xml"),
        "word/numbering.xml": numbering,
    }
    with ZipFile(path, "x", compression=ZIP_STORED) as package:
        for name, content in parts.items():
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, DECLARATION + content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=FIXTURE, help="新 DOCX 路径，不覆盖已有文件")
    make_docx(parser.parse_args().output)
