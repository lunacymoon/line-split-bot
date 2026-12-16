"""分帳核心演算法：平均分攤與最少轉帳結算。純函式，不碰 IO。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Sequence


@dataclass(frozen=True)
class Transfer:
    debtor: str
    creditor: str
    amount: int


def split_evenly(amount: int, participants: Sequence[str], payer: str) -> Dict[str, int]:
    """把 amount（整數元）平均分給 participants。"""
    return split_weighted(amount, {name: 1 for name in participants}, payer)


def split_weighted(amount: int, weights: Mapping[str, int], payer: str) -> Dict[str, int]:
    """依份數分攤 amount（整數元）。例如 {小明: 2, 小華: 1} 分 900 → 600 / 300。

    先依比例取整數，除不盡的零頭由付款人優先吸收（若付款人有參與），
    其餘依名單順序各多分 1 元，確保每筆分攤加總永遠等於原金額。
    """
    if amount <= 0:
        raise ValueError("金額必須大於 0")
    people = [name for name, w in weights.items() if w > 0]
    if not people:
        raise ValueError("至少要有一位分攤者")
    total_w = sum(weights[p] for p in people)

    shares = {name: amount * weights[name] // total_w for name in people}
    remainder = amount - sum(shares.values())
    order = ([payer] if payer in shares else []) + [p for p in people if p != payer]
    for i in range(remainder):
        shares[order[i % len(order)]] += 1
    return shares


def balances(entries: Iterable[tuple[str, int, Mapping[str, int]]]) -> Dict[str, int]:
    """由 (付款人, 金額, 分攤) 計算每人淨額：正數 = 別人欠他，負數 = 他欠別人。"""
    net: Dict[str, int] = {}
    for payer, amount, shares in entries:
        net[payer] = net.get(payer, 0) + amount
        for name, share in shares.items():
            net[name] = net.get(name, 0) - share
    return net


def settle(net: Mapping[str, int]) -> List[Transfer]:
    """用貪婪法產生轉帳清單：每次讓欠最多的人付給被欠最多的人。

    最多 n-1 筆轉帳，實務上通常接近最少筆數。結果是確定性的（同額時依名字排序）。
    """
    if sum(net.values()) != 0:
        raise ValueError("帳目不平衡，淨額加總必須為 0")

    creditors = sorted(((v, k) for k, v in net.items() if v > 0), key=lambda x: (-x[0], x[1]))
    debtors = sorted(((-v, k) for k, v in net.items() if v < 0), key=lambda x: (-x[0], x[1]))
    creditors_l = [[v, k] for v, k in creditors]
    debtors_l = [[v, k] for v, k in debtors]

    transfers: List[Transfer] = []
    while creditors_l and debtors_l:
        creditors_l.sort(key=lambda x: (-x[0], x[1]))
        debtors_l.sort(key=lambda x: (-x[0], x[1]))
        credit, creditor = creditors_l[0]
        debt, debtor = debtors_l[0]
        pay = min(credit, debt)
        transfers.append(Transfer(debtor=debtor, creditor=creditor, amount=pay))
        creditors_l[0][0] -= pay
        debtors_l[0][0] -= pay
        creditors_l = [c for c in creditors_l if c[0] > 0]
        debtors_l = [d for d in debtors_l if d[0] > 0]
    return transfers
