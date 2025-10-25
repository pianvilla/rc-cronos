# Kivy - Reloj + Modificar Hora + Guardar + Impresión Bluetooth ESC/POS (Android)
# Versión con UI responsiva (tamaño automático y giro):
# - Se elimina Window.size fijo
# - Se ajustan tamaños de reloj, botones, lista y status según pantalla/orientación

from kivy.config import Config
Config.set('graphics', 'resizable', True)
Config.set('graphics', 'orientation', 'auto')
Config.set('graphics', 'fullscreen', 'auto')
Config.set('graphics', 'width', '0')
Config.set('graphics', 'height', '0')
Config.write()

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput
from kivy.metrics import dp, sp
from datetime import datetime, timedelta
from threading import Thread
import os, re

# -------- Integraciones Android/plyer opcionales --------
try:
    from plyer import filechooser
except Exception:
    filechooser = None

def pedir_permisos_android():
    try:
        from android.permissions import request_permissions, Permission
        request_permissions([
            Permission.BLUETOOTH,
            Permission.BLUETOOTH_ADMIN,
            Permission.BLUETOOTH_CONNECT,
            Permission.BLUETOOTH_SCAN,
            Permission.ACCESS_FINE_LOCATION
        ])
    except Exception:
        pass

def bt_listar_emparejados():
    try:
        from jnius import autoclass
        BluetoothAdapter = autoclass('android.bluetooth.BluetoothAdapter')
        adapter = BluetoothAdapter.getDefaultAdapter()
        if adapter is None or not adapter.isEnabled():
            return []
        paired = adapter.getBondedDevices()
        return [(dev.getName(), dev.getAddress()) for dev in paired.toArray()]
    except Exception:
        return []

def bt_enviar(mac: str, data: bytes) -> str:
    try:
        from jnius import autoclass
        BluetoothAdapter = autoclass('android.bluetooth.BluetoothAdapter')
        UUID = autoclass('java.util.UUID')
        uuid_spp = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
        adapter = BluetoothAdapter.getDefaultAdapter()
        if adapter is None:
            return "❌ Este dispositivo no tiene Bluetooth."
        if not adapter.isEnabled():
            return "❌ Bluetooth apagado. Activá Bluetooth."
        if adapter.isDiscovering():
            adapter.cancelDiscovery()
        device = adapter.getRemoteDevice(mac)
        socket = device.createRfcommSocketToServiceRecord(uuid_spp)
        socket.connect()
        out = socket.getOutputStream()
        out.write(data); out.flush()
        socket.close()
        return "✅ Enviado a la impresora."
    except Exception as e:
        return f"❌ Error BT: {e}"

def escpos_header_centrado_grande():
    return b"\x1b@\x1b!\x30\x1b\x61\x01"
def escpos_footer():
    return b"\n\n\n"

class BtnPlano(Button):
    def __init__(self, **kw):
        kw.setdefault("background_normal", "")
        kw.setdefault("background_down", "")
        super().__init__(**kw)

class HHMMSSInput(TextInput):
    def __init__(self, **kw):
        kw.setdefault("multiline", False)
        kw.setdefault("write_tab", False)
        kw.setdefault("halign", "center")
        super().__init__(**kw)
        self._updating = False
        self.text = ""
    @staticmethod
    def _digits_only(s: str) -> str:
        return re.sub(r"\D", "", s)
    @staticmethod
    def _format_hhmmss(d: str) -> str:
        if len(d) <= 2:
            return d
        elif len(d) <= 4:
            return d[:2] + ":" + d[2:]
        else:
            return d[:2] + ":" + d[2:4] + ":" + d[4:]
    @staticmethod
    def _cursor_from_digit_index(digit_index: int) -> int:
        if digit_index <= 0: return 0
        if digit_index == 1: return 1
        if digit_index == 2: return 3
        if digit_index == 3: return 4
        if digit_index == 4: return 6
        return 7
    @staticmethod
    def _digit_index_from_cursor(cursor_pos: int) -> int:
        if cursor_pos <= 0: return 0
        if cursor_pos == 1: return 1
        if cursor_pos == 2: return 2
        if cursor_pos == 3: return 2
        if cursor_pos == 4: return 3
        if cursor_pos == 5: return 4
        if cursor_pos == 6: return 4
        return 5
    def insert_text(self, substring, from_undo=False):
        if self._updating: return
        digits_in = self._digits_only(substring)
        if not digits_in: return
        current_digits = self._digits_only(self.text)
        cur_pos = self.cursor_index()
        insert_idx = self._digit_index_from_cursor(cur_pos)
        new_digits = current_digits[:insert_idx] + digits_in + current_digits[insert_idx:]
        new_digits = new_digits[:6]
        new_text = self._format_hhmmss(new_digits)
        new_digit_cursor = min(insert_idx + len(digits_in), len(new_digits))
        new_cursor = self._cursor_from_digit_index(new_digit_cursor)
        self._updating = True
        self.text = new_text
        self.cursor = (new_cursor, 0)
        self._updating = False
    def do_backspace(self, from_undo=False, mode='bkspc'):
        if self._updating: return
        current_digits = self._digits_only(self.text)
        if not current_digits: return
        cur_pos = self.cursor_index()
        if cur_pos in (3, 6): cur_pos -= 1
        digit_idx = self._digit_index_from_cursor(cur_pos)
        if digit_idx == 0: return
        new_digits = current_digits[:digit_idx-1] + current_digits[digit_idx:]
        new_text = self._format_hhmmss(new_digits)
        new_cursor_digit = digit_idx - 1
        new_cursor = self._cursor_from_digit_index(new_cursor_digit)
        self._updating = True
        self.text = new_text
        self.cursor = (new_cursor, 0)
        self._updating = False

class AzulBox(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(0, 0, 1, 1)
            self.rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._upd, size=self._upd)
    def _upd(self, *args):
        self.rect.pos = self.pos
        self.rect.size = self.size

class ListaConScroll(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation='horizontal', spacing=6, **kwargs)
        self._contenedor = BoxLayout(orientation='vertical', size_hint_y=None, spacing=4)
        self._contenedor.bind(minimum_height=self._contenedor.setter('height'))
        self.scroll = ScrollView(size_hint=(1, 1))
        self.scroll.add_widget(self._contenedor)
        self.add_widget(self.scroll)
    def add_line(self, text):
        # font_size y height se ajustarán luego por _apply_responsive_styles
        lbl = Label(text=text, color=(1,1,1,1), font_size=sp(22), bold=True,
                    size_hint=(1,None), height=dp(38))
        self._contenedor.add_widget(lbl)
        Clock.schedule_once(lambda *_: setattr(self.scroll,'scroll_y',0),0)
    def clear(self):
        self._contenedor.clear_widgets()

class AppUI(AzulBox):
    def __init__(self, **kwargs):
        super().__init__(orientation='vertical', padding=[10,5,10,10], spacing=6, **kwargs)
        pedir_permisos_android()

        # Título
        self.title_label = Label(text="Hora Oficial", font_size=sp(28), bold=True,
                                 color=(1,1,1,1), size_hint=(1,None), height=dp(40))
        self.add_widget(self.title_label)

        # Reloj
        self.clock_label = Label(text="--:--:--.000", font_size=sp(64), bold=True,
                                 color=(1,1,1,1), size_hint=(1,None), height=dp(78))
        self.add_widget(self.clock_label)

        # Lista de marcas
        self.lista = ListaConScroll(size_hint=(1,1))
        self.add_widget(self.lista)

        # Imprimir
        self.btn_imprimir = BtnPlano(text="Imprimir Hora Actual", size_hint=(1,None), height=dp(44),
                                     background_color=(1,0,0,1), color=(1,1,1,1))
        self.add_widget(self.btn_imprimir)

        # Fila 1: Guardar / Guardar en... / Nuevo
        fila1 = BoxLayout(size_hint=(1,None), height=dp(44), spacing=8)
        self.btn_guardar = BtnPlano(text="Guardar", background_color=(1,1,1,1), color=(0,0,0,1))
        self.btn_guardar_en = BtnPlano(text="Guardar en...", background_color=(0.6,0.8,1,1), color=(0,0,0,1))
        self.btn_nuevo = BtnPlano(text="Nuevo Orden", background_color=(0,1,0,1), color=(0,0,0,1))
        fila1.add_widget(self.btn_guardar); fila1.add_widget(self.btn_guardar_en); fila1.add_widget(self.btn_nuevo)
        self.add_widget(fila1)

        # Fila 2: (abreviados) Modificar / Restablecer / Impresora
        fila2 = BoxLayout(size_hint=(1,None), height=dp(44), spacing=8)
        self.btn_modificar = BtnPlano(text="Modificar Hora", background_color=(1,1,0,1), color=(0,0,0,1))
        self.btn_reset = BtnPlano(text="Restablecer Hora", background_color=(0.2,0.2,0.2,1), color=(1,1,1,1))
        self.btn_impresora = BtnPlano(text="Impresora", background_color=(0.6,0.8,1,1), color=(0,0,0,1))
        fila2.add_widget(self.btn_modificar); fila2.add_widget(self.btn_reset); fila2.add_widget(self.btn_impresora)
        self.add_widget(fila2)

        # Status
        self.status = Label(text="", size_hint=(1,None), height=dp(28), color=(1,1,1,1))
        self.add_widget(self.status)

        # Estado interno
        self.manual_time=None
        self.contador=0
        self.bt_dispositivos=[]
        self.bt_mac_sel=""
        self.bt_nombre_sel=""

        # Eventos
        Clock.schedule_interval(self._tick,0.01)
        self.btn_imprimir.bind(on_release=self._imprimir)
        self.btn_guardar.bind(on_release=self._guardar_por_defecto)
        self.btn_guardar_en.bind(on_release=self._guardar_en_carpeta_elegida)
        self.btn_nuevo.bind(on_release=self._nuevo)
        self.btn_modificar.bind(on_release=self._abrir_popup_modificar_hora)
        self.btn_reset.bind(on_release=self._reset_hora)
        self.btn_impresora.bind(on_release=self._abrir_popup_impresora)

        # Precarga lista BT
        self._cargar_bt()

        # ------------------ UI RESPONSIVA ------------------
        # Lista de botones para escalado
        self._all_buttons = []
        self._all_buttons += [self.btn_imprimir]
        self._all_buttons += [self.btn_guardar, self.btn_guardar_en, self.btn_nuevo]
        self._all_buttons += [self.btn_modificar, self.btn_reset, self.btn_impresora]

        # Aplicar estilos responsivos iniciales y bind a cambios de tamaño/giro
        self._apply_responsive_styles()
        Window.bind(size=self._on_window_size)
        # ---------------------------------------------------

    # ---------- Bluetooth ----------
    def _cargar_bt(self):
        self.bt_dispositivos = bt_listar_emparejados()

    def _abrir_popup_impresora(self,*_):
        cont = AzulBox(orientation='vertical', padding=12, spacing=8)
        lbl_sel = Label(text="Impresora actual: "+(self.bt_nombre_sel or "(ninguna)"),
                        color=(1,1,1,1), size_hint=(1,None), height=dp(28))

        self._cargar_bt()
        opciones = [f"{n} — {m}" for n,m in self.bt_dispositivos] or ["(No hay emparejados)"]
        spinner = Spinner(text=opciones[0], values=opciones, size_hint=(1,None), height=dp(44))

        cont.add_widget(lbl_sel); cont.add_widget(spinner)

        fila_acc=BoxLayout(size_hint=(1,None),height=dp(40),spacing=6)
        btn_actualizar=BtnPlano(text="Actualizar",background_color=(0.6,0.8,1,1),color=(0,0,0,1))
        btn_probar=BtnPlano(text="Probar",background_color=(0.8,1,0.6,1),color=(0,0,0,1))
        fila_acc.add_widget(btn_actualizar); fila_acc.add_widget(btn_probar)
        cont.add_widget(fila_acc)

        fila_ok=BoxLayout(size_hint=(1,None),height=dp(40),spacing=6)
        btn_ok=BtnPlano(text="Aceptar",background_color=(0,1,0,1),color=(0,0,0,1))
        btn_cancel=BtnPlano(text="Cancelar",background_color=(1,0,0,1),color=(1,1,1,1))
        fila_ok.add_widget(btn_ok); fila_ok.add_widget(btn_cancel)
        cont.add_widget(fila_ok)

        popup=Popup(title="Impresora Bluetooth",content=cont,size_hint=(0.9,0.55),auto_dismiss=False)

        def get_sel():
            texto=spinner.text or ""
            if "—" in texto:
                nombre,mac=texto.split("—",1)
                return nombre.strip(),mac.strip()
            return "",""

        def on_actualizar(*_):
            self._cargar_bt()
            nuevas=[f"{n} — {m}" for n,m in self.bt_dispositivos] or ["(No hay emparejados)"]
            spinner.values=nuevas; spinner.text=nuevas[0]
            self._msg("Dispositivos BT actualizados.")

        def on_probar(*_):
            nombre,mac=get_sel()
            if not mac: self._msg("Elegí una impresora."); return
            self._msg(f"Probando: {nombre}…")
            payload=escpos_header_centrado_grande()+b"TEST CONEXION\n"+escpos_footer()
            Thread(target=self._enviar_bt_async,args=(mac,payload)).start()

        def on_ok(*_):
            nombre,mac=get_sel()
            if not mac: self._msg("No seleccionaste impresora."); return
            self.bt_nombre_sel=nombre; self.bt_mac_sel=mac
            self._msg(f"Impresora seleccionada: {nombre} ({mac})")
            popup.dismiss()

        btn_actualizar.bind(on_release=on_actualizar)
        btn_probar.bind(on_release=on_probar)
        btn_ok.bind(on_release=on_ok)
        btn_cancel.bind(on_release=lambda *_:popup.dismiss())
        popup.open()

    def _enviar_bt_async(self,mac,payload):
        r=bt_enviar(mac,payload)
        Clock.schedule_once(lambda *_:self._msg(r),0)

    # ---------- Reloj ----------
    def _tick(self,dt):
        ahora=self.manual_time or datetime.now()
        if self.manual_time:
            self.manual_time+=timedelta(seconds=dt)
        ms=int(ahora.microsecond/1000)
        self.clock_label.text=ahora.strftime("%H:%M:%S")+f".{ms:03d}"

    # ---------- Guardar / Imprimir ----------
    def _texto_log(self):
        lineas=[w.text for w in self.lista._contenedor.children[::-1] if isinstance(w,Label)]
        return "\n".join(lineas)+"\n" if lineas else ""

    def _guardar_por_defecto(self,*_):
        nombre=f"horarios_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        with open(nombre,"w",encoding="utf-8") as f:
            f.write(self._texto_log())
        self._msg(f"Guardado en {os.path.abspath(nombre)}")

    def _guardar_en_carpeta_elegida(self,*_):
        if filechooser is None:
            self._msg("El selector de archivos no está disponible (plyer).")
            return
        nombre_sugerido=f"horarios_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        try:
            selection=filechooser.save_file(title="Guardar archivo", filename=nombre_sugerido, filters=["*.txt"])
        except Exception:
            selection=None
        if not selection:
            self._msg("Guardado cancelado."); return
        destino=selection[0]
        contenido=self._texto_log()
        if destino.startswith("content://"):
            try:
                from jnius import autoclass
                PythonActivity=autoclass('org.kivy.android.PythonActivity')
                activity=PythonActivity.mActivity
                Uri=autoclass('android.net.Uri'); uri=Uri.parse(destino)
                resolver=activity.getContentResolver()
                out=resolver.openOutputStream(uri)
                if out is None: raise RuntimeError("No se pudo abrir stream")
                out_writer=autoclass('java.io.OutputStreamWriter')(out,'UTF-8')
                out_writer.write(contenido); out_writer.flush(); out_writer.close(); out.close()
                self._msg("Guardado correctamente (Android SAF).")
            except Exception as e:
                self._msg(f"No se pudo guardar: {e}")
        else:
            try:
                with open(destino,"w",encoding="utf-8") as f:
                    f.write(contenido)
                self._msg(f"Guardado en {destino}")
            except Exception as e:
                self._msg(f"No se pudo guardar: {e}")

    def _imprimir(self,*_):
        self.contador+=1
        linea=f"{self.contador}. {self.clock_label.text}"
        self.lista.add_line(linea)
        if not self.bt_mac_sel:
            self._msg("Elegí impresora: botón 'Impresora'."); return
        payload=escpos_header_centrado_grande()+(linea+"\n").encode("utf-8")+escpos_footer()
        self._msg(f"Enviando a {self.bt_nombre_sel}…")
        Thread(target=self._enviar_bt_async,args=(self.bt_mac_sel,payload)).start()

    def _nuevo(self,*_):
        self.lista.clear(); self.contador=0; self._msg("Nuevo orden generado.")

    def _reset_hora(self,*_):
        self.manual_time=None; self._msg("Hora oficial restablecida.")

    def _msg(self,texto):
        self.status.text=texto

    # ---------- Popup Modificar Hora ----------
    def _abrir_popup_modificar_hora(self,*_):
        cont=AzulBox(orientation='vertical',padding=12,spacing=8)
        lbl=Label(text="Ingresá nueva hora (HH:MM:SS):",color=(1,1,1,1))
        ti=HHMMSSInput(hint_text="HH:MM:SS",size_hint=(1,None),height=dp(48),
                       foreground_color=(1,1,1,1),background_color=(0,0,0.35,1),
                       cursor_color=(1,1,1,1),font_size=sp(22))
        fila=BoxLayout(size_hint=(1,None),height=dp(44),spacing=8)
        btn_ok=BtnPlano(text="OK",background_color=(0,1,0,1),color=(0,0,0,1))
        btn_cancel=BtnPlano(text="Cancelar",background_color=(1,0,0,1),color=(1,1,1,1))
        fila.add_widget(btn_ok); fila.add_widget(btn_cancel)
        cont.add_widget(lbl); cont.add_widget(ti); cont.add_widget(fila)
        popup=Popup(title="Modificar Hora",content=cont,size_hint=(0.9,0.45),auto_dismiss=False)

        def on_open(*_):
            ti.focus=True
            ti.cursor=(0,0)
        popup.bind(on_open=on_open)

        def on_ok(*_):
            texto=ti.text.strip()
            if not re.fullmatch(r"\d{2}:\d{2}:\d{2}",texto):
                self._msg("Formato inválido. Usá HH:MM:SS."); return
            hh,mm,ss=map(int,texto.split(":"))
            if not (0<=hh<=23 and 0<=mm<=59 and 0<=ss<=59):
                self._msg("Horario inválido. Ej: 22:15:30."); return
            ahora=datetime.now()
            self.manual_time=ahora.replace(hour=hh,minute=mm,second=ss,microsecond=0)
            self._msg(f"Hora fijada: {texto}")
            popup.dismiss()

        def on_key(window,key,scancode,codepoint,modifiers):
            if not popup.parent: return False
            if key in (13,271): on_ok(); return True
            if key in (27,): popup.dismiss(); return True
            return False

        btn_ok.bind(on_release=on_ok)
        btn_cancel.bind(on_release=lambda *_: popup.dismiss())
        Window.bind(on_key_down=on_key)
        popup.bind(on_dismiss=lambda *_: Window.unbind(on_key_down=on_key))
        popup.open()

    # ---------- UI Responsiva ----------
    def _apply_responsive_styles(self, *_):
        w, h = Window.size
        portrait = h >= w
        min_side = min(w, h)

        # Factores ajustables
        clock_factor_portrait = 0.11
        clock_factor_land    = 0.10
        title_factor         = 0.045
        btn_font_factor      = 0.035
        btn_height_factor    = 0.075
        list_font_factor     = 0.032
        list_row_h_factor    = 0.055
        status_font_factor   = 0.028
        status_h_factor      = 0.045

        clock_factor = clock_factor_portrait if portrait else clock_factor_land

        self.title_label.font_size = sp(int(min_side * title_factor))

        self.clock_label.font_size = sp(int(min_side * clock_factor))
        self.clock_label.height    = dp(int(self.clock_label.font_size * 1.2))

        btn_font = sp(int(min_side * btn_font_factor))
        btn_h    = dp(int(min_side * btn_height_factor))
        for b in self._all_buttons:
            b.font_size = btn_font
            b.height    = btn_h

        row_font = sp(int(min_side * list_font_factor))
        row_h    = dp(int(min_side * list_row_h_factor))
        for wdg in self.lista._contenedor.children:
            if hasattr(wdg, "font_size"):
                wdg.font_size = row_font
            if hasattr(wdg, "height"):
                wdg.height = row_h

        self.status.font_size = sp(int(min_side * status_font_factor))
        self.status.height    = dp(int(min_side * status_h_factor))

        base_pad = int(min_side * 0.02)
        self.padding = [base_pad, int(base_pad * 0.6), base_pad, base_pad]

    def _on_window_size(self, *_):
        self._apply_responsive_styles()

class AppMaqueta(App):
    def build(self):
        # IMPORTANTE: no fijar Window.size para permitir tamaño/giro automáticos
        return AppUI()

if __name__ == "__main__":
    AppMaqueta().run()
# Escribe tu código aquí :-)
