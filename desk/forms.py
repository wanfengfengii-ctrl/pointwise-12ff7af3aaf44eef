from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import TYPE_CHECKING
from urllib.parse import parse_qs

from desk.briefs import SEAT_LABELS, SEATS
from desk.sheets import PrintSheet
from draft.pages import validate_page_number

if TYPE_CHECKING:
    from desk.returns import ReturnDecision
    from release.reprints import ReprintReturnDecision, ReprintReceipt, ReprintSlip


@dataclass(frozen=True)
class ReturnSubmission:
    book: str
    seat: str
    sheet_id: int
    option: str


@dataclass(frozen=True)
class ReprintReturnSubmission:
    book: str
    slip_id: int
    left_option: str
    right_option: str
    seat: str
    page: int


def parse_fields(encoded):
    return parse_qs(
        encoded, keep_blank_values=True, strict_parsing=True,
        max_num_fields=32, encoding='utf-8', errors='strict',
    )


def field_value(fields, name, *, default=None):
    values = fields.get(name)
    if values is None and default is not None:
        return default
    if values is None or len(values) != 1:
        raise ValueError(f'字段 {name} 必须提交一次。')
    return values[0]


def positive_identifier(value):
    if not value.isascii() or not value.isdecimal():
        raise ValueError('编号必须是正整数。')
    number = int(value)
    if not 0 < number <= 2**63 - 1:
        raise ValueError('编号超出有效范围。')
    return number


def parse_return_form(fields):
    if set(fields) != {'book', 'seat', 'sheet', 'option'}:
        raise ValueError('报回需要原网页中的册、席、纸单和实印选项。')
    book = field_value(fields, 'book')
    seat = field_value(fields, 'seat')
    sheet_id = positive_identifier(field_value(fields, 'sheet'))
    option = field_value(fields, 'option')
    if not all((book, seat, option)):
        raise ValueError('报回字段不能为空。')
    return ReturnSubmission(book, seat, sheet_id, option)


def parse_reprint_return_form(fields):
    if set(fields) != {'book', 'slip', 'left_option', 'right_option', 'seat', 'page'}:
        raise ValueError('实补报回需要册、补印联、两席原单选项、补印席和页号。')
    book = field_value(fields, 'book')
    slip_id = positive_identifier(field_value(fields, 'slip'))
    left_option = field_value(fields, 'left_option')
    right_option = field_value(fields, 'right_option')
    seat = field_value(fields, 'seat')
    page = field_value(fields, 'page')
    if not all((book, left_option, right_option)):
        raise ValueError('实补报回字段不能为空。')
    if seat not in SEATS:
        raise ValueError('补印席必须是 left 或 right。')
    if not page.isascii() or not page.isdecimal():
        raise ValueError('页号必须是正整数。')
    return ReprintReturnSubmission(
        book, slip_id, left_option, right_option, seat, validate_page_number(int(page)),
    )


def render_sheet_form(sheet: PrintSheet, action='/return'):
    book = escape(sheet.book)
    seat = escape(sheet.seat)
    choices = []
    for option in sheet.options:
        key = escape(option.quote)
        choices.append(
            f'<label><input type="radio" name="option" value="{escape(option.value)}" '
            f'data-quote="{key}" data-page="{option.page}" data-number="{option.number}" required> '
            f'{key} → 第 {option.page} 页（选项 {option.number}）</label>'
        )
    return (
        f'<section><h1>{SEAT_LABELS[sheet.seat]}纸单 #{sheet.id}</h1>'
        f'<p>册 {book} · 编印轮次 #{sheet.round_id}</p>'
        '<p>从这张纸单选择实际印出的索引并报回。</p>'
        f'<form action="{escape(action)}" method="post">'
        f'<input type="hidden" name="book" value="{book}">'
        f'<input type="hidden" name="seat" value="{seat}">'
        f'<input type="hidden" name="sheet" value="{sheet.id}">'
        '<fieldset><legend>实际印选</legend>' + ''.join(choices) + '</fieldset>'
        '<button type="submit">报回实印</button></form></section>'
    )


def render_return_result(decision: ReturnDecision):
    body = f'<section><h1>实印报回</h1><p>{escape(decision.message)}</p>'
    actual = decision.actual
    if actual is not None:
        option = actual.option
        body += (
            f'<p>{SEAT_LABELS[actual.seat]}纸单 #{actual.sheet_id} · '
            f'选项 {option.number} · {escape(option.quote)} → 第 {option.page} 页</p>'
        )
    return body + '</section>'


def _render_slip_group(group: ReprintGroup):
    if group.direct:
        verdict = '直接成册，只准沿用两张原印。'
        kind = '直成'
    else:
        actions = '；'.join(
            f'{SEAT_LABELS[action.seat]}补 {escape(action.quote)} → 第 {action.page} 页'
            for action in group.actions
        )
        verdict = f'须补一席索引：{actions}'
        kind = '须补'
    return (
        f'<tr><td>{escape(group.left_option)}</td><td>{escape(group.right_option)}</td>'
        f'<td>{kind}</td><td>{verdict}</td></tr>'
    )


def render_slip_page(slip: ReprintSlip, receipt: ReprintReceipt | None, action='/reprint-return'):
    if slip.policy == 'all':
        policy_text = '每个须补组授权签发时全部合格的补印动作（policy=all）。'
    else:
        policy_text = '每个须补组只授权一项补印动作（policy=single）。'
    rows = ''.join(_render_slip_group(group) for group in slip.groups)
    book = escape(slip.book)
    receipt_html = '<p>尚无实补执。</p>'
    if receipt is not None:
        receipt_html = (
            f'<p>实补执 #{receipt.id}：左单 {escape(receipt.left_option)} ＋ 右单 {escape(receipt.right_option)}，'
            f'{SEAT_LABELS[receipt.seat]}补 {escape(receipt.quote)} → 第 {receipt.page} 页。</p>'
        )
    return f'''
<section><h1>条件补印联 #{slip.id}</h1>
<p>册 {book} · 编印轮次 #{slip.round} · 签发修订 #{slip.issued_revision}</p>
<p>许可规则：{policy_text}</p>
<table><thead><tr><th>左席原单选项</th><th>右席原单选项</th><th>成册方式</th><th>可采用的动作</th></tr></thead>
<tbody>{rows}</tbody></table>{receipt_html}</section>
<section><h2>报回实补</h2>
<p>两席照原单报齐实印后，凭本联号、两笔原印和实际补印动作报回。</p>
<form action="{escape(action)}" method="post">
<input type="hidden" name="book" value="{book}">
<input type="hidden" name="slip" value="{slip.id}">
<label>左席原单选项 <input name="left_option" required></label>
<label>右席原单选项 <input name="right_option" required></label>
<label>补印席 <select name="seat">
<option value="left">左席</option><option value="right">右席</option></select></label>
<label>补印页号 <input name="page" type="number" min="1" required></label>
<button type="submit">报回实补</button></form></section>'''


def render_reprint_return_result(decision: ReprintReturnDecision):
    body = f'<section><h1>实补报回</h1><p>{escape(decision.message)}</p>'
    receipt = decision.receipt
    if receipt is not None:
        body += (
            f'<p>补印联 #{receipt.slip} · 实补执 #{receipt.id} · '
            f'{SEAT_LABELS[receipt.seat]} {escape(receipt.quote)} → 第 {receipt.page} 页</p>'
        )
    return body + '</section>'
