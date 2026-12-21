"""Private Telegram notifications; separate from the audit log and Mini App."""
def _length(value):
    return len(value.encode("utf-16-le")) // 2


def amount(value, unit="AVI"):
    whole, fraction = divmod(abs(value), 100)
    number = str(whole) + (f".{fraction:02d}".rstrip("0") if fraction else "")
    return ("-" if value < 0 else "") + number + " " + unit


class Message:
    def __init__(self, emoji, emoji_id, title):
        self.text = ""
        self.entities = []
        self.add(emoji, "custom_emoji", custom_emoji_id=emoji_id)
        self.add(" ")
        self.add(title, "bold")
        self.add("\n")

    def add(self, value, kind=None, **extra):
        value = str(value)
        if kind and value:
            self.entities.append({"type": kind, "offset": _length(self.text),
                                  "length": _length(value), **extra})
        self.text += value

    def field(self, label, value, copyable=False):
        self.add(label + ":", "bold")
        self.add(" ")
        self.add(value, "code" if copyable else None)
        self.add("\n")

    def finish(self, uid, transaction=None, test=False):
        if transaction is not None:
            self.field("Транзакция", transaction, True)
        if test:
            self.add("Тестовый режим. Реального платежа не было.\n")
        self.add("\n")
        self.field("ID пользователя", uid, True)
        return {"text": self.text.rstrip("\n"), "entities": self.entities}


def purchase(uid, op, product, qty, cost):
    m = Message("✅", "5444856076954520455", "Покупка оформлена!")
    m.field("Товар", f"{product} х{qty}")
    m.field("Списано с баланса", amount(cost))
    return m.finish(uid, op)


def transfer(uid, op, other, value, *, incoming=False, fee=0):
    m = Message("💸", "5472250091332993630",
                "Пополнение получено!" if incoming else "Перевод доставлен!")
    m.field("Сумма", amount(value))
    m.field("Отправитель" if incoming else "Получатель", other, True)
    if not incoming and fee:
        m.field("Комиссия", amount(fee))
    return m.finish(uid, op)


def deposit_request(uid, op, method, source, expected, *, bonus=0):
    m = Message("📝", "5386367538735104399", "Заявка на пополнение отправлена")
    m.field("Сумма", amount(source, {"RUB": "₽", "KZT": "₸", "STARS": "Stars"}[method]))
    m.field("Сумма к зачислению", amount(expected))
    if bonus:
        m.add("Бонус учтён предварительно, при подтверждении проверяется повторно.\n")
    return m.finish(uid, op, test=True)


def deposit_approved(uid, op, credited):
    m = Message("✅", "5314682799398090174", "Пополнение подтверждено!")
    m.field("Зачислено", amount(credited))
    return m.finish(uid, op, test=True)


def deposit_rejected(uid, op):
    m = Message("❌", "5386367538735104399", "Пополнение отменено")
    m.add("По вопросам обратитесь в поддержку.\n")
    return m.finish(uid, op, test=True)


def adjustment(uid, op, delta, reason):
    m = Message("💰", "5472030678633684592", "Баланс изменен!")
    m.field("Зачислено" if delta > 0 else "Снято", amount(abs(delta)))
    m.field("Причина", reason)
    return m.finish(uid, op)


def block(uid, blocked):
    if blocked:
        m = Message("🚫", "5240241223632954241", "Вы заблокированы")
        m.add("По всем вопросам обращайтесь в поддержку\n")
    else:
        m = Message("✅", "5339112148175959615", "Вы были разблокированы")
        m.add("Удачного пользования, не нарушайте наши правила.\n")
    return m.finish(uid)
