"""Native OpenDocument cell edits and formula generation for published models."""
from __future__ import annotations

from datetime import datetime
import json
from math import isfinite
from pathlib import Path
from xml.dom import Node, minidom
from zipfile import ZipFile

TABLE = "table:"
OFFICE = "office:"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_ROWS = 1048576
RAW_COLS = ("A", "B", "C", "D", "E")
CATALOG_KEYS = ("id", "name", "event", "side", "unit", "kind", "direction", "protocol")
HEADER = 6


def repeat(node, attr):
    return int(node.getAttribute(attr) or 1)


def repeated(node, attr, n):
    if n > 1:
        node.setAttribute(attr, str(n))
    elif node.hasAttribute(attr):
        node.removeAttribute(attr)


def children(node, tag):
    return [n for n in node.childNodes if n.nodeType == Node.ELEMENT_NODE and n.tagName == tag]


def split(node, attr, before, after):
    if before:
        first = node.cloneNode(True)
        repeated(first, attr, before)
        node.parentNode.insertBefore(first, node)
    if after:
        last = node.cloneNode(True)
        repeated(last, attr, after)
        node.parentNode.insertBefore(last, node.nextSibling)
    repeated(node, attr, 1)
    return node


def element(parent, tag, attrs=None, text=None):
    e = parent.ownerDocument.createElement(tag)
    for key, value in (attrs or {}).items():
        e.setAttribute(key, str(value))
    if text is not None:
        e.appendChild(parent.ownerDocument.createTextNode(str(text)))
    parent.appendChild(e)
    return e


def by_pos(parent, tag, attr, pos, create=False):
    offset = 1
    nodes = children(parent, tag)
    for node in nodes:
        limit = offset + repeat(node, attr)
        if pos < limit:
            if create and limit - offset > 1:
                split(node, attr, pos - offset, limit - pos - 1)
            return node
        offset = limit
    if create:
        if pos > offset:
            repeated(element(parent, tag), attr, pos - offset)
        return element(parent, tag)
    return None


def row(sheet, r, create=False):
    return by_pos(sheet, TABLE+"table-row", TABLE+"number-rows-repeated", r, create)


def cell(sheet, r, c, create=False):
    tr = row(sheet, r, create)
    return None if tr is None else by_pos(tr, TABLE+"table-cell", TABLE+"number-columns-repeated", c, create)


def set_value(node, value, *, formula=False, style=None):
    for name in list(node.attributes.keys()):
        if name.startswith(("office:", "calcext:")) or name == "table:formula":
            node.removeAttribute(name)
    for ch in list(node.childNodes):
        if ch.nodeType == Node.ELEMENT_NODE and ch.tagName == "text:p":
            node.removeChild(ch)
    if style:
        node.setAttribute("table:style-name", style)
    if formula:
        node.setAttribute("table:formula","of:="+value)
    elif value is None or value == "":
        pass
    elif isinstance(value, datetime):
        node.setAttribute("office:value-type", "date")
        node.setAttribute("office:date-value", value.isoformat())
        element(node, "text:p", text=value.strftime(DATE_FORMAT))
    elif isinstance(value, (int,float)):
        if not isfinite(value):
            raise ValueError("A numeric cell must be finite.")
        node.setAttribute("office:value-type","float")
        node.setAttribute("office:value",str(value))
        for line in str(value).split("\n"):
            element(node,"text:p",text=line)
    else:
        node.setAttribute("office:value-type","string")
        for line in str(value).split("\n"):
            element(node,"text:p",text=line)


def get_value(node):
    if node is None:
        return None
    kind = node.getAttribute("office:value-type")
    if kind == "date":
        return node.getAttribute("office:date-value")
    if kind == "time":
        return ("time", node.getAttribute("office:time-value"))
    if kind in ("float","percentage","currency"):
        number = float(node.getAttribute("office:value"))
        return int(number) if number.is_integer() else number
    if kind in ("string",""):
        if node.hasAttribute("office:string-value"):
            return node.getAttribute("office:string-value")
        def plain(n):
            if n.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
                return n.data
            if n.nodeType != Node.ELEMENT_NODE:
                return ""
            if n.tagName == "text:s":
                return " " * int(n.getAttribute("text:c") or 1)
            if n.tagName in ("text:tab", "text:line-break"):
                return "\t" if n.tagName == "text:tab" else "\n"
            return "".join(plain(ch) for ch in n.childNodes)
        text = "\n".join(plain(p) for p in children(node, "text:p"))
        return text or None
    raise ValueError("Unsupported input cell type: "+kind)


def put(sheet, r, c, value, **kwargs):
    set_value(cell(sheet,r,c,True),value,**kwargs)


def tables(doc):
    return {s.getAttribute("table:name"):s for s in doc.getElementsByTagName("table:table")}


def sheet_rows(sheet, start, width):
    """Read only populated cells, preserving worksheet row numbers and sparse rows."""
    result = {}
    pos = 1
    for tr in children(sheet, "table:table-row"):
        span = repeat(tr,"table:number-rows-repeated")
        if pos+span > start:
            values=[]
            for item in children(tr,"table:table-cell"):
                count=min(width-len(values),repeat(item,"table:number-columns-repeated"))
                if count<1:
                    break
                values.extend([get_value(item)]*count)
            if any(v is not None and v!="" for v in values):
                values += [None]*(width-len(values))
                for n in range(max(pos,start), pos+span):
                    result[n]=values
        pos+=span
    return result


def clear_grade_caches(doc):
    for sheet in tables(doc).values():
        name = sheet.getAttribute("table:name")
        if name not in ("Scorecard", "Log", "VersionLayout") and not (name.startswith("Scores") and name[6:].isdigit()):
            continue
        for item in sheet.getElementsByTagName("table:table-cell"):
            if not item.hasAttribute("table:formula"):
                continue
            for attr in list(item.attributes.keys()):
                if attr.startswith(("office:", "calcext:")):
                    item.removeAttribute(attr)
            for child in list(item.childNodes):
                if child.nodeType == Node.ELEMENT_NODE and child.tagName == "text:p":
                    item.removeChild(child)


def pack(source, target, doc):
    with ZipFile(source) as old, ZipFile(target,"w") as new:
        for info in old.infolist():
            new.writestr(info, doc.toxml(encoding="utf-8") if info.filename=="content.xml" else old.read(info))


def load_dom(path):
    with ZipFile(path) as z:
        return minidom.parseString(z.read("content.xml"))


def col(n):
    result=""
    while n:
        n, digit=divmod(n-1,26)
        result=chr(65+digit)+result
    return result


def knot_x(event, raw):
    if raw is None:
        return 0
    if event["transform"]=="speed":
        return 1/raw
    if event["transform"]=="negate":
        return -raw
    return raw


def n(x):
    return format(float(x),".17g")


def curve_formula(event, x):
    knots=[(knot_x(event,v),float(y)) for v,y in event["knots"]]
    a,b=knots[-2:]
    result=n(b[1])
    if event["tail"]=="log":
        result += "+("+n(b[1]-a[1])+")*LN(1+("+x+"-("+n(b[0])+"))/("+n(b[0]-a[0])+"))"
    for lo,hi in reversed(list(zip(knots,knots[1:]))):
        line="("+n(lo[1])+")+("+x+"-("+n(lo[0])+"))*("+n(hi[1]-lo[1])+")/("+n(hi[0]-lo[0])+")"
        result="IF("+x+"<="+n(hi[0])+";"+line+";"+result+")"
    return "IF("+x+"<="+n(knots[0][0])+";0;"+result+")"


def means(terms, exponent, incomplete):
    refs=[ref for ref,_ in terms]
    positive=[(ref,w) for ref,w in terms if w>0]
    total=sum(w for _,w in positive)
    if not positive:
        raise ValueError("Every scored category needs positive weight.")
    p=n(exponent)
    weighted="+".join("("+n(w/total)+")*POWER("+ref+";"+p+")" for ref,w in positive)
    value="POWER("+weighted+";1/("+p+"))"
    if incomplete:
        value="IF(COUNT("+";".join(refs)+")="+str(len(refs))+";"+value+';"")'
    return value


def build_version(doc, version, catalog, sheetname, styles):
    """Create one auditable calculation sheet with benches and links to the observation log."""
    spreadsheet=doc.getElementsByTagName("office:spreadsheet")[0]
    sheet=element(spreadsheet,"table:table",{"table:name":sheetname})
    for style in styles["columns"]:
        element(sheet,"table:table-column", {"table:style-name":style} if style else {})
    rs={}
    def write(r,c,value,style=None,formula=False):
        if r not in rs:
            rs[r]=row(sheet,r,True)
        item=by_pos(rs[r],"table:table-cell","table:number-columns-repeated",c,True)
        set_value(item,value,style=style,formula=formula)
    def hdr(r,labels):
        for i,val in enumerate(labels,1):write(r,i,val,styles["header"])
    def form(r,c,formula,style=None):
        write(r,c,formula,style or styles["points"],True)
    write(2,1,version["name"],styles["title"])
    write(4,1,"Use Scorecard to select the model and historical cutoff.")
    write(6,1,version.get("description", ""))
    hdr(9,["Model","Combined","Left","Right","Tested","Required"])
    write(10,1,version["id"])
    hdr(12,["Category","Weight","Combined","Left","Right","Tested","Required","Power"])
    events=version["events"]
    groups=version["groups"]
    er=15+len(groups)
    hdr(er,["Test","Category","Weight","Left grade","Right grade","Combined","Tested","Required"])
    mr=er+3+len(events)
    hdr(mr,["ID","Measurement","Unit","Latest test","Raw result","Tested","Grade","Transformed","Entries at time","Body weight","Assistance","Curve","Raw benchmark / points"])
    metas={int(m["id"]):m for m in catalog}
    raw_ranges={c:f"[$Log.${c}$7]:INDEX([$Log.${c}$1:.${c}$1048576];[$VersionLayout.$B$14])" for c in RAW_COLS}
    dts,ids,values,bws,assists=[raw_ranges[c] for c in RAW_COLS]
    missing=version["missing"]=="incomplete"
    rr=mr
    for j,event in enumerate(events):
        r=er+1+j; members=[]
        for metric in event["ids"]:
            rr+=1; members.append(rr)
            m=metas[int(metric)]
            for c,v in enumerate([metric,m["name"],"s" if m["kind"]=="duration" else m["unit"]],1):write(rr,c,v)
            testid=f"[.A{rr}]"; stamp=f"[.D{rr}]"; raw=f"[.E{rr}]"; x=f"[.H{rr}]"
            filt=f'{ids};{testid};{dts};{stamp};{values};"<>"'
            form(rr,14,f'COM.MICROSOFT.MAXIFS({dts};{ids};{testid};{dts};">0";{dts};"<="&IF(COUNT([$Scorecard.$B$6]);[$Scorecard.$B$6];NOW());{values};"<>")')
            form(rr,4,f'IF([.N{rr}]=0;"";[.N{rr}])',styles["date"])
            form(rr,9,f"IF(COUNT({stamp})=0;0;COUNTIFS({filt}))")
            form(rr,6,f'IF([.I{rr}]=1;1;0)')
            form(rr,5,f'IF(COUNT({stamp})=0;"";IF([.I{rr}]<>1;"Duplicate";IF(COUNTIFS({ids};{testid};{dts};{stamp};{values};"U");"U";SUMIFS({values};{filt}))))')
            expr="1/"+raw if event["transform"]=="speed" else "-"+raw if event["transform"]=="negate" else raw
            guard=f"OR(COUNT({raw})=0;{raw}<=0)" if event["transform"]=="speed" else f"COUNT({raw})=0"
            form(rr,8,f'IF({guard};"";{expr})')
            rule=curve_formula(event,x)
            if event.get("assist"):
                assist=event["assist"];bw=f"[.J{rr}]";aw=f"[.K{rr}]"
                form(rr,10,f'SUMIFS({bws};{filt})')
                form(rr,11,f'SUMIFS({assists};{filt})')
                rule=f"IF(AND({raw}=0;{bw}>0;{aw}>0;{aw}<={bw});{n(assist['max_points'])}*POWER(1-{aw}/{bw};{n(assist['exponent'])});{rule})"
            empty='""' if missing else "0"
            form(rr,7,f'IF([.F{rr}]=0;{empty};IF({raw}="U";0;IF(COUNT({x})=0;0;{rule})))')
            write(rr,12,event["tail"])
            write(rr,13,"    ".join(("zero speed" if v is None else format(v,"g"))+" / "+format(y,"g") for v,y in event["knots"]))
        for c,v in enumerate([event["name"],event["group"],event["weight"]],1):write(r,c,v)
        for c,i in [(4,members[0]),(5,members[-1])]:
            form(r,c,f'IF(COUNT([.G{i}]);[.G{i}];"")')
        low=n(version["side_low_weight"])
        form(r,6,f'IF(COUNT([.D{r}:.E{r}])=2;{low}*MIN([.D{r}:.E{r}])+(1-{low})*MAX([.D{r}:.E{r}]);"")')
        form(r,7,"+".join(f"[.F{i}]" for i in members));write(r,8,len(members))
    for g,group in enumerate(groups):
        r=13+g
        subset=[(er+1+i,e["weight"]) for i,e in enumerate(events) if e["group"]==group["name"]]
        write(r,1,group["name"]);write(r,2,group["weight"]);write(r,8,group["power"])
        for c,letter in [(3,"F"),(4,"D"),(5,"E")]:
            form(r,c,means([(f"[.{letter}{i}]",w) for i,w in subset],group["power"],missing))
        form(r,6,"+".join(f"[.G{i}]" for i,w in subset));form(r,7,"+".join(f"[.H{i}]" for i,w in subset))
    for c,letter in [(2,"C"),(3,"D"),(4,"E")]:
        form(10,c,means([(f"[.{letter}{13+i}]",g["weight"]) for i,g in enumerate(groups)],version["body_power"],missing))
    form(10,5,f"SUM([.F13:.F{12+len(groups)}])");form(10,6,f"SUM([.G13:.G{12+len(groups)}])")
    return sheet


def styles_of(doc):
    layout=tables(doc)["VersionLayout"]
    def style(r,c):
        return cell(layout,r,c).getAttribute("table:style-name")
    cols=[]
    for node in children(layout,"table:table-column"):
        cols.extend([node.getAttribute("table:style-name")]*min(13-len(cols),repeat(node,"table:number-columns-repeated")))
        if len(cols)==13: break
    # A zero date/time should be blank on a model worksheet.
    return dict(columns=cols,title=style(2,1),header=style(12,1),points=style(7,8),date=style(7,4))


def write_model(doc, version, catalog, row_number, name):
    models=tables(doc)["Models"]
    content=json.dumps(version,ensure_ascii=True,separators=(",",":"),allow_nan=False)
    chunks=[content[i:i+24000] for i in range(0,len(content),24000)]
    for c,val in enumerate([version["id"],version["name"],name,*chunks],1):
        put(models,row_number,c,val)
    build_version(doc,version,catalog,name,styles_of(doc))


def write_catalog(doc, catalog, start):
    defs=tables(doc)["Catalog"]
    for r,metric in enumerate(catalog,start):
        for c,key in enumerate(CATALOG_KEYS,1):
            put(defs,r,c,metric[key])


def log_formulas(r):
    lookup=lambda idx:f'VLOOKUP([.B{r}];[$Catalog.$A$7:.$H$1048576];{idx};0)'
    return [f'IF(COUNT([.B{r}])=0;"";IFERROR({lookup(2)};"Unknown test"))',
            f'IF(COUNT([.B{r}])=0;"";IFERROR(IF({lookup(6)}="duration";"s";{lookup(5)});"Unknown test"))']


def blank_template(base, output, catalog, models):
    doc=load_dom(base)
    sh=tables(doc)
    for t in sh.values():
        # LibreOffice's XLSX filter emits a full-width style tail. It contains no data.
        for tr in children(t,"table:table-row"):
            cells=children(tr,"table:table-cell")
            if cells and repeat(cells[-1],"table:number-columns-repeated")>1000:
                tr.removeChild(cells[-1])
        cols=children(t,"table:table-column")
        if cols and repeat(cols[-1],"table:number-columns-repeated")>1000:
            t.removeChild(cols[-1])
    put(sh["VersionLayout"],14,2,'IFERROR(LOOKUP(2;1/ISNUMBER([$Log.$B$7:.$B$1048576]);ROW([$Log.$B$7:.$B$1048576]));7)',formula=True)
    put(sh["VersionLayout"],14,1,"Last occupied numeric test ID row")
    hidden=element(doc.getElementsByTagName("office:automatic-styles")[0],"style:style",{"style:name":"taVersionLayout","style:family":"table"})
    element(hidden,"style:table-properties",{"table:display":"false"})
    sh["VersionLayout"].setAttribute("table:style-name","taVersionLayout")
    # Give the complete local date and time room to display without truncation.
    clock_width=element(doc.getElementsByTagName("office:automatic-styles")[0],"style:style",{"style:name":"coFitnessClock","style:family":"table-column"})
    element(clock_width,"style:table-column-properties",{"style:column-width":"5.0cm"})
    by_pos(sh["Scorecard"],"table:table-column","table:number-columns-repeated",2,True).setAttribute("table:style-name","coFitnessClock")
    # Text selector permits identifiers like 2.0 without Calc converting them to numbers.
    styles=doc.getElementsByTagName("office:automatic-styles")[0]
    txtstyle=element(styles,"number:text-style",{"style:name":"FitnessText"})
    element(txtstyle,"number:text-content")
    sel=element(styles,"style:style",{"style:name":"ceModelSelector","style:family":"table-cell","style:data-style-name":"FitnessText"})
    element(sel,"style:table-cell-properties",{"fo:background-color":"#fef1cd"})
    score=sh["Scorecard"];log=sh["Log"]
    log_date=cell(log,7,1).getAttribute("table:style-name")
    children(log,"table:table-column")[0].setAttribute("table:default-cell-style-name",log_date)
    put(score,5,2,models[0]["id"],style="ceModelSelector")
    def validations():
        spreadsheet=doc.getElementsByTagName("office:spreadsheet")[0]
        ds=element(spreadsheet,"table:content-validations")
        spreadsheet.insertBefore(ds,children(spreadsheet,"table:table")[0])
        for key,source,baseid in [("fitnessModels","Models","Scorecard.B5"),("fitnessTests","Catalog","Log.B7")]:
            element(ds,"table:content-validation",{"table:name":key,"table:condition":f"of:cell-content-is-in-list([${source}.$A$7:.$A$1048576])","table:allow-empty-cell":"true","table:display-list":"unsorted","table:base-cell-address":baseid})
    validations()
    cell(score,5,2).setAttribute("table:content-validation-name","fitnessModels")
    for r in range(7,107):
        cell(log,r,1,True).setAttribute("table:style-name",log_date)
        cell(log,r,2,True).setAttribute("table:content-validation-name","fitnessTests")
        for c,formula in enumerate(log_formulas(r),7):
            put(log,r,c,formula,formula=True)
    write_catalog(doc,catalog,7)
    for i,v in enumerate(models,1):
        write_model(doc,v,catalog,6+i,f"Scores{i}")
    put(score,5,8,'IFERROR(VLOOKUP([.B5];[$Models.$A$7:.$C$1048576];3;0);"")',formula=True)
    def reference(address):
        return 'INDIRECT([.$H$5]&".'+address+'")'
    def fetch(address):
        link=reference(address)
        return f'IF([.$H$5]="";"";IF(COUNT({link});{link};""))'
    for c,target in [(2,"B10"),(4,"C10"),(6,"D10")]:put(score,8,c,fetch(target),formula=True)
    for c,target in [(2,"E10"),(4,"F10")]:put(score,10,c,fetch(target),formula=True)
    for r in range(13,20):
        put(score,r,1,f'IF([.$H$5]="";"";{reference("A"+str(r))})',formula=True)
        for c,letter in [(2,"C"),(3,"D"),(4,"E"),(5,"B"),(6,"F"),(7,"G")]:
            put(score,r,c,fetch(letter+str(r)),formula=True)
    put(score,21,1,"Open a Scores tab for individual grades, raw benchmarks and category weights.")
    pack(base,output,doc)


if __name__=="__main__":
    import sys
    path=Path(__file__).parent
    blank_template(sys.argv[1],path/"fitness_template.ods",json.loads((path/"catalog.json").read_text()),json.loads((path/"models.json").read_text()))
