"""Offline recording names, visual identities and cancellable list traversal."""
import base64
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def encode(image):
    return base64.b64encode(cv2.imencode('.png', image)[1]).decode('ascii')


def decode(value):
    return cv2.imdecode(np.frombuffer(base64.b64decode(value), np.uint8), cv2.IMREAD_COLOR)


def signature(image, *, cleartype=False):
    gray = image[:,:,1] if cleartype else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    background = float(np.median(gray))
    if background > 160:
        mask = (gray < background * (.77 if cleartype else .70)).astype(np.uint8)*255
    else:
        mask = (gray > (128 if cleartype else 170)).astype(np.uint8)*255
    points = cv2.findNonZero(mask)
    if points is None:
        raise RuntimeError('录制名称被遮挡或为空，请保持录制列表完整可见')
    x,y,w,h = cv2.boundingRect(points)
    return cv2.resize(mask[y:y+h,x:x+w], (480,32), interpolation=cv2.INTER_AREA), w/h


def looks_alike(first, second, threshold=.94):
    aa, ar = first
    bb, br = second
    if abs(ar-br)/max(ar,br) > .035:
        return False
    if cv2.matchTemplate(aa, bb, cv2.TM_CCOEFF_NORMED)[0,0] <= threshold:
        return False
    # A single changed digit can occupy less than 1% of a long title.
    # Compare local strokes as well as the complete line.
    difference = cv2.absdiff(aa,bb).reshape(32,24,20).sum(axis=(0,2))
    ink = np.maximum(aa,bb).reshape(32,24,20).sum(axis=(0,2))
    return bool(np.all(difference <= .25*ink + 5*255))


def same_title(a, b):
    if looks_alike(signature(a), signature(b)):
        return True
    # LDPlayer changes the antialiased fringes when a row is hovered or scrolled.
    # Require the green-channel glyph shapes to match almost exactly in this case.
    return looks_alike(signature(a, cleartype=True), signature(b, cleartype=True), .995)


def same_detail(a, b):
    if a is None or b is None:
        return True
    def mask(image):
        gray = cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        contrast = np.abs(gray.astype(np.int16)-int(np.median(gray)))
        return (contrast > 30).astype(np.uint8)*255
    left, right = mask(a), mask(b)
    if not np.any(left) or not np.any(right):
        return not np.any(left) and not np.any(right)
    return looks_alike(signature(cv2.cvtColor(left,cv2.COLOR_GRAY2BGR)),
                       signature(cv2.cvtColor(right,cv2.COLOR_GRAY2BGR)), .965)


def same_row(a, b):
    return same_title(a[1],b[1]) and same_detail(a[0].detail,b[0].detail)


def selection_index(records, previous):
    if previous:
        title = decode(previous['image'])
        detail = decode(previous['detail']) if previous.get('detail') else None
        matches = [i for i,record in enumerate(records)
                   if record.get('provider','mumu') == previous.get('provider','mumu')
                   and record.get('occurrence',1) == previous.get('occurrence',1)
                   and record.get('copies',1) == previous.get('copies',1)
                   and same_title(decode(record['image']),title)
                   and (detail is None or not record.get('detail')
                        or same_detail(decode(record['detail']),detail))]
        if len(matches)==1:
            return matches[0]
    return 0


def recording_specs(text):
    duration = re.search(r'(?:\d+\s*分\s*)?\d+\s*秒|执行至手动停止', text)
    size = re.search(r'(\d{3,4})\s*[×xX*]\s*(\d{3,4})', text)
    parts = [duration.group().replace(' ','')] if duration else []
    if size:
        parts.append('×'.join(size.groups()))
    return ' · '.join(parts)


def read_names(images, script, check=lambda: None):
    """OCR one sheet of enlarged title strips using Windows' local Chinese OCR."""
    if not images:
        return []
    sheet = np.full((len(images)*70, 1400, 3), 255, np.uint8)
    for i, im in enumerate(images):
        gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        background = float(np.median(gray))
        if background > 160:
            gray = np.clip((gray.astype(float)-30)*255/max(1,background-30),0,255).astype(np.uint8)
        else:
            gray = 255-np.clip((gray.astype(float)-100)*255/155, 0, 255).astype(np.uint8)
        ratio = min(2., 1380/im.shape[1], 50/im.shape[0])
        enlarged = cv2.resize(gray, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_CUBIC)
        h,w = enlarged.shape
        sheet[i*70+10:i*70+10+h,10:10+w] = cv2.cvtColor(enlarged,cv2.COLOR_GRAY2BGR)
    with tempfile.TemporaryDirectory(prefix='tuntun-ocr-') as directory:
        source, output = Path(directory)/'names.png', Path(directory)/'names.json'
        source.write_bytes(cv2.imencode('.png',sheet)[1].tobytes())
        shell = str(Path(os.environ.get('SystemRoot', r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe')
        with open(Path(directory)/'error.txt','wb') as errors:
            process = subprocess.Popen([shell,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                                        '-File',str(script),'-ImagePath',str(source),'-OutputPath',str(output)],
                                       stdout=subprocess.DEVNULL, stderr=errors,
                                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            end = time.monotonic()+20
            try:
                while process.poll() is None:
                    check()
                    if time.monotonic()>end:
                        raise RuntimeError('录制名称识别超时，请重试')
                    time.sleep(.05)
                check()
                if process.returncode or not output.exists():
                    raise RuntimeError('Windows 中文文字识别不可用；请安装“简体中文”的光学字符识别功能，或使用手动校准')
                lines = json.loads(output.read_text(encoding='utf-8-sig'))
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
    words = [[] for _ in images]
    for line in lines:
        for word in line['words']:
            index = int((word['y']+word['h']/2)//70)
            if 0 <= index < len(images):
                words[index].append(word)
    return [''.join(w['text'] for w in sorted(row,key=lambda w:w['x'])) or '（名称未识别，请查看截图）' for row in words]


def ld_record_names(images, directory, scale, fallback, check):
    """Match visible glyphs to local .record filenames; use OCR for unconfirmed rows."""
    if directory is None:
        return fallback(images)
    def glyphs(gray):
        x, y, w, h = cv2.boundingRect((gray > 80).astype(np.uint8))
        if not w or not h:
            return None
        return cv2.resize(gray[y:y+h,x:x+w], (240,32)), w/h

    try:
        font = ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts/msyh.ttc'), max(1,round(12*scale)))
        candidates = []
        for path in directory.glob('*.record'):
            check()
            text = path.stem
            box = font.getbbox(text)
            canvas = Image.new('L', (max(1,box[2]-box[0]), max(1,box[3]-box[1])))
            ImageDraw.Draw(canvas).text((-box[0],-box[1]), text, font=font, fill=255)
            glyph = glyphs(np.asarray(canvas))
            if glyph:
                candidates.append((text, *glyph))
    except OSError:
        return fallback(images)
    names = []
    for image in images:
        check()
        gray = cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        visible = glyphs(cv2.subtract(gray, int(np.median(gray))))
        scores = []
        if visible:
            sample, aspect = visible
            for name, template, ratio in candidates:
                fit = min(aspect,ratio)/max(aspect,ratio)
                if fit > .85:
                    score = float(cv2.matchTemplate(sample,template,cv2.TM_CCOEFF_NORMED)[0,0])*fit
                    scores.append((score,name))
        scores.sort(reverse=True)
        unique = scores and scores[0][0] >= .85 and (len(scores)==1 or scores[0][0]-scores[1][0] >= .045)
        names.append(scores[0][1] if unique else None)
    missing = [i for i,name in enumerate(names) if name is None]
    if missing:
        for i,name in zip(missing, fallback([images[i] for i in missing])):
            names[i] = name
    return names


class RecordingList:
    def __init__(self, locator, capture, scroll, wait, check, post, ocr):
        self.locator, self.capture, self.scroll = locator, capture, scroll
        self.wait, self.check, self.post, self.ocr = wait, check, post, ocr

    def page(self):
        self.check()
        frame, _ = self.capture()
        rows = self.locator.macro_rows(frame)
        # Wait until the same rows settle after scrolling.
        for _ in range(8):
            self.wait(.15)
            frame, _ = self.capture()
            fresh = self.locator.macro_rows(frame)
            if fresh and len(rows)==len(fresh) and all(same_row(a,b) and max(abs(x-y) for x,y in zip(a[0].center,b[0].center))<=2 for a,b in zip(rows,fresh)):
                self.thumb = self.locator.scrollbar(frame)
                return fresh
            rows = fresh
        if not rows:
            raise RuntimeError('未找到完整的录制名称和播放箭头，请展开列表、停止录制并移开遮挡窗口')
        raise RuntimeError('录制列表仍在移动或被遮挡，请保持窗口不动后重试')

    def walk(self):
        self.scrolled = False
        self.check()
        frame, _ = self.capture()
        first = self.locator.macro_rows(frame)
        if self.locator.light_list_fits(frame,first):
            self.wait(.15)
            frame, _ = self.capture()
            rows = self.locator.macro_rows(frame)
            if (self.locator.light_list_fits(frame,rows) and len(rows)==len(first)
                and all(a[0].center==b[0].center and same_row(a,b) for a,b in zip(first,rows))):
                yield rows, 0
                return
        self.scrolled = True
        self.scroll(12000)
        self.wait(.35)
        previous = []
        last_shift = None
        last_thumb = None
        while True:
            rows = self.page()
            thumb_move = self.thumb[0]-last_thumb[0] if self.thumb and last_thumb else None
            if thumb_move is not None and thumb_move < -2*self.thumb[4]:
                raise RuntimeError('扫描期间录制列表向上移动，请保持列表顺序后重试')
            if not previous and self.thumb and self.thumb[0] > self.thumb[2]+6*self.thumb[4]:
                raise RuntimeError('未能滚动到列表顶部，请确认操作录制窗口可以接收滚轮输入')
            if previous and not thumb_move and len(rows)==len(previous) and all(same_row(a,b) and a[0].center==b[0].center for a,b in zip(previous,rows)):
                if self.thumb and self.thumb[1] < self.thumb[3]-12*self.thumb[4]:
                    raise RuntimeError('列表尚未到底，但无法继续滚动，请检查窗口遮挡和滚轮设置')
                return
            overlap = 0
            if previous:
                candidates = []
                for count in range(min(len(previous),len(rows)),0,-1):
                    shift = previous[-count][0].center[1]-rows[0][0].center[1]
                    if shift < -2 or (shift<1 and thumb_move):
                        continue
                    if all(same_row(a,b) and abs(a[0].center[1]-b[0].center[1]-shift)<=3
                           for a,b in zip(previous[-count:],rows[:count])):
                        candidates.append((count,shift))
                if not candidates:
                    raise RuntimeError('滚动跨度过大或列表内容已变化，请增大录制窗口高度后重新识别')
                if len(candidates)>1:
                    # A run of identical rows can have several apparent overlaps.
                    # Only accept a shift consistent with the measured wheel step.
                    candidates = [(n,dy) for n,dy in candidates if last_shift is not None
                                  and abs(dy-last_shift)<=max(3,rows[0][0].scale*2)]
                    if len(candidates)!=1:
                        raise RuntimeError('翻页交界的录制外观完全相同，无法确认移动行数；请增高录制窗口后重试')
                overlap,last_shift = candidates[0]
            yield rows, overlap
            previous = rows
            last_thumb = self.thumb
            self.scroll(-120)
            self.wait(.25)

    def scan(self):
        items = []
        try:
            for rows, overlap in self.walk():
                items.extend(rows[overlap:])
                self.post(f'正在识别录制列表：已找到 {len(items)} 项。F9 可停止。')
            if not items:
                raise RuntimeError('录制列表为空')
            images = [title for _,title in items]
            records = []
            for offset in range(0,len(images),20):
                batch = images[offset:offset+20]
                names = self.ocr(batch)
                records.extend(dict(name=name, image=encode(im), provider=self.locator.provider) for name,im in zip(names,batch))
            # Preserve each physical row. Visually identical copies are selectable by
            # their occurrence in the current list, including copies on another page.
            groups = []
            keys = [signature(title) for title in images]
            for i,(match,_) in enumerate(items):
                self.check()
                if match.detail is not None:
                    records[i]['detail'] = encode(match.detail)
                group = next((g for g in groups if looks_alike(keys[i],keys[g[0]])), None)
                if group is None:
                    groups.append([i])
                else:
                    group.append(i)
            for group in groups:
                if len(group)<2:
                    continue
                details = [items[i][0].detail for i in group]
                labels = []
                if all(d is not None for d in details):
                    for offset in range(0,len(details),20):
                        labels.extend(recording_specs(text) for text in self.ocr(details[offset:offset+20]))
                for pos,i in enumerate(group):
                    copies = [j for j in group if same_detail(items[i][0].detail,items[j][0].detail)]
                    info = [labels[pos]] if labels and labels[pos] else []
                    if len(copies)>1:
                        rank = copies.index(i)+1
                        records[i].update(occurrence=rank,copies=len(copies))
                        info.append(f'同外观第 {rank}/{len(copies)} 项')
                    if info:
                        records[i]['name'] = '〔'+' · '.join(info)+'〕 '+records[i]['name']
            return records
        finally:
            # Do not send additional input when F9 cancels.
            self.check()
            if self.scrolled:
                self.scroll(12000)
                self.wait(.35)

    def locate(self, record):
        if record.get('provider','mumu') != self.locator.provider:
            raise RuntimeError('所选录制来自另一种模拟器，请在当前模拟器重新校准并选择录制')
        target = decode(record['image'])
        detail = decode(record['detail']) if record.get('detail') else None
        def matches(row):
            return same_title(row[1],target) and same_detail(row[0].detail,detail)

        copies = record.get('copies',1)
        rank = record.get('occurrence',1)
        if copies>1 or (detail is None and self.locator.provider=='mumu'):
            total = sum(sum(matches(row) for row in rows[overlap:]) for rows,overlap in self.walk())
            if total != copies:
                raise RuntimeError('同名录制数量已变化，请刷新列表并重新选择。')
        seen = 0
        for rows, overlap in self.walk():
            for row in rows[overlap:]:
                if matches(row):
                    seen += 1
                    if seen == rank:
                        return row[0]
        raise RuntimeError('找不到所选录制，可能已重命名、被遮挡或正在运行；请刷新录制列表')
