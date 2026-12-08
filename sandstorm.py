"""Screen-driven 沙暴来袭 flow. Coordinates are relative to the capture origin."""
import time

import cv2
import numpy as np


# Coordinates on the 640 x 360 reference game area, excluding the MuMu title bar.
ACTIVITY_ORIGIN = (317, 70)  # Top left of the fixed Shukaku artwork template.
REGIONS = {
    'match': (435, 250, 640, 335),
    'activity': (262, 36, 510, 172),
    'confirm': (295, 275, 452, 360),
    'selection_heading': (30, 75, 155, 151),
    'pause': (553, 0, 640, 74),
    'exit_menu': (168, 185, 326, 269),
    'exit_notice': (180, 125, 461, 204),
    'exit_confirm': (245, 185, 397, 269),
    'banner': (75, 95, 565, 273),
}
LABELS = dict(match='开始匹配', confirm='选人页的确定', pause='右上角暂停',
              exit_menu='暂停菜单的退出战斗', exit_confirm='提示框的退出战斗')

CONFIRM_SETTLE = .60
CONFIRM_HOLD = .10
CONFIRM_RETRY_AFTER = 1.5
MATCH_HOLD = .08
MATCH_RETRY_AFTER = 2.0
# The pointer can cover the lettering after a missed click. Require both the
# activity artwork and two stable button observations at this threshold.
MATCH_THRESHOLD = .80


def region(game, name):
    x, y, scale = game
    left, top, right, bottom = REGIONS[name]
    return (round(x + left * scale), round(y + top * scale),
            round(x + right * scale), round(y + bottom * scale))


def banner_ink(frame, size):
    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    blue, green, red = cv2.split(small)
    # Isolate the orange-red lettering from the brown battlefield.
    return cv2.inRange(cv2.subtract(red, green), 48, 255) & cv2.inRange(red, 146, 255) & cv2.inRange(cv2.subtract(red, blue), 75, 255)


class SandstormFlow:
    def __init__(self, locator, capture, capture_region, click, wait, check, post, now=time.perf_counter):
        self.locator = locator
        self.capture = capture
        self.capture_region = capture_region
        self.click = click
        self.wait = wait
        self.check = check
        self.post = post
        self.now = now
        self.banner_templates = [banner_ink(locator.assets[name], (126, 42))
                                 for name in ('banner_large', 'banner_mid', 'banner_small')]

    def visible_banner(self, frame):
        ink = banner_ink(frame, (245, 89))
        return any(cv2.minMaxLoc(cv2.matchTemplate(ink, template, cv2.TM_CCOEFF_NORMED))[1] >= .69
                   for template in self.banner_templates)

    def match_page(self, game_hint=None, timeout=25):
        deadline = self.now() + timeout
        previous = None
        while self.now() < deadline:
            self.check()
            frame, _ = self.capture()
            art = self.locator.find(frame, 'activity', region(game_hint, 'activity') if game_hint else None,
                                    game_hint[2] if game_hint else None)
            if art:
                scale = art.scale
                game = (art.box[0] - ACTIVITY_ORIGIN[0]*scale,
                        art.box[1] - ACTIVITY_ORIGIN[1]*scale, scale)
                match = self.locator.find(frame, 'match', region(game, 'match'), scale, threshold=MATCH_THRESHOLD)
                if match and previous and max(abs(a-b) for a,b in zip(match.center, previous.center)) <= 4:
                    return match, game
                previous = match
            else:
                previous = None
            self.wait(.08)
        raise RuntimeError('未找到沙暴来袭活动页的开始匹配按钮，请检查游戏画面及遮挡。')

    def button(self, name, game, timeout=25):
        deadline = self.now() + timeout
        previous = None
        while self.now() < deadline:
            self.check()
            frame, _ = self.capture()
            match = self.locator.find(frame, name, region(game, name),
                                      game[2], threshold=.79 if name == 'pause' else .84)
            if match and previous and max(abs(a-b) for a,b in zip(match.center, previous.center)) <= 4:
                if name != 'exit_confirm' or self.locator.find(frame, 'exit_notice', region(game, 'exit_notice'), game[2]):
                    return match
            previous = match
            self.wait(.08)
        raise RuntimeError(f'未找到{LABELS[name]}，请检查游戏画面及遮挡。')

    def enter(self, calibrated_game=None):
        self.post('识别沙暴来袭活动页和开始匹配。')
        match, game = self.match_page(calibrated_game)
        self.click(match.center, hold_seconds=MATCH_HOLD)
        self.post('等待选人页和确定按钮稳定，使用当前角色。')
        deadline = self.now() + 25
        retry_at = self.now() + MATCH_RETRY_AFTER
        previous_match = None
        retried = False
        saw_selection = False
        stable_since = None
        anchor = None
        while self.now() < deadline:
            self.check()
            frame, _ = self.capture()
            button, heading = self.selection_controls(game, frame)
            if button or heading:
                saw_selection = True
            if button and heading:
                if anchor is None or max(abs(a-b) for a,b in zip(button.center,anchor)) > 4:
                    anchor, stable_since = button.center, self.now()
                if self.now()-stable_since >= CONFIRM_SETTLE:
                    self.click(button.center, hold_seconds=CONFIRM_HOLD)
                    break
            else:
                anchor = None
            if not saw_selection and not retried and self.now() >= retry_at:
                art = self.locator.find(frame, 'activity', region(game, 'activity'), game[2])
                current = self.locator.find(frame, 'match', region(game, 'match'), game[2], threshold=MATCH_THRESHOLD) if art else None
                if current and max(abs(a-b) for a,b in zip(current.center,match.center)) > 4:
                    current = None
                if current and previous_match and max(abs(a-b) for a,b in zip(current.center,previous_match.center)) <= 4:
                    self.post('仍在活动页，重新定位并补点一次「开始匹配」。')
                    self.click(current.center, hold_seconds=MATCH_HOLD)
                    retried = True
                previous_match = current
            self.wait(.08)
        else:
            if retried and not saw_selection:
                raise RuntimeError('已补点一次「开始匹配」，仍未看到选人页。请手动确认模拟器能否响应。')
            raise RuntimeError('选人页的「更换忍者」和「确定」未稳定出现，请检查模拟器画面。')
        self.post('等待画面中央出现「强敌来袭」。')
        return game

    def selection_controls(self, game, frame=None):
        if frame is None:
            frame, _ = self.capture()
        button = self.locator.find(frame, 'confirm', region(game,'confirm'), game[2], threshold=.84)
        heading = self.locator.find(frame, 'selection_heading', region(game,'selection_heading'), game[2])
        return button, heading

    def await_banner(self, game):
        box = region(game, 'banner')
        deadline = self.now() + 75
        next_check = self.now()
        unchanged_since = None
        absent_since = None
        retried = False
        checking_selection = True
        while self.now() < deadline:
            self.check()
            frame = self.capture_region(box)
            if self.visible_banner(frame):
                return self.now()
            if checking_selection and self.now() >= next_check:
                button, heading = self.selection_controls(game)
                now = self.now()
                next_check = now + .12
                if button and heading:
                    absent_since = None
                    if unchanged_since is None:
                        unchanged_since = now
                    elif now-unchanged_since >= CONFIRM_RETRY_AFTER:
                        if retried:
                            raise RuntimeError('补点后仍停在选人页，请手动确认并检查模拟器响应。')
                        self.post('仍在选人页，重新识别后补点一次「确定」。')
                        self.click(button.center, hold_seconds=CONFIRM_HOLD)
                        retried = True
                        unchanged_since = None
                else:
                    unchanged_since = None
                    if button or heading:
                        absent_since = None
                    elif absent_since is None:
                        absent_since = now
                    elif now-absent_since >= .12:
                        checking_selection = False
            self.wait(.006)
        raise RuntimeError('等待「强敌来袭」超时。')

    def calibrate(self):
        game = self.enter()
        self.await_banner(game)
        for name in ('pause', 'exit_menu', 'exit_confirm'):
            self.post(f'已进入战斗，正在识别{LABELS[name]}。')
            self.click(self.button(name, game).center)
        self.post('等待返回沙暴来袭活动页。')
        self.match_page(game)
        return game

    def run(self, delay_ms, trigger, calibrated_game):
        game = self.enter(calibrated_game)
        detected = self.await_banner(game)
        remaining = detected + delay_ms / 1000 - self.now()
        if remaining > 0:
            self.wait(remaining)
        self.check()
        sent = trigger()
        self.post(f'已点击所选录制一次。识别到发出点击用时 {(sent-detected)*1000:.1f} 毫秒，设定延后 {delay_ms} 毫秒。')
