from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.types import KeyboardButton

def main_menu_kb():
    kb = ReplyKeyboardBuilder()
    kb.add(
        KeyboardButton(text="🧪 Choose exam"),
        KeyboardButton(text="🎙 Start practice"),
        KeyboardButton(text="🧩 Topics"),
        KeyboardButton(text="📈 Profile"),
        KeyboardButton(text="❓ Help")
    )
    return kb.as_markup(resize_keyboard=True)

def exam_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="TOEFL Speaking", callback_data="exam:toefl")
    kb.button(text="DET Speaking",   callback_data="exam:det")
    kb.adjust(2)
    return kb.as_markup()

def toefl_tasks_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Task 1 (Independent)", callback_data="task:toefl_t1")
    kb.button(text="Task 2 (Integrated)",  callback_data="task:toefl_t2")
    kb.adjust(1)
    return kb.as_markup()

from aiogram.utils.keyboard import InlineKeyboardBuilder

def det_tasks_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Describe an image",  callback_data="task:det_image")
    kb.button(text="Answer a question", callback_data="task:det_question")
    kb.button(text="Read then speak",  callback_data="task:det_read")
    kb.button(text="Listen then speak", callback_data="task:det_listen")
    kb.button(text="Interview",        callback_data="task:det_interview")
    kb.adjust(1)
    return kb.as_markup()

