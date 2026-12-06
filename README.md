# FinTrack Pro

Aplicación de finanzas personales para COP 2047. Frontend en Angular y API en Python/FastAPI con SQLite. Incluye cuentas de usuario, registro de ingresos y gastos, resumen mensual y límites por categoría.

## Requisitos
- Python 3.11 o superior
- Node.js 22.22.3 o superior y npm

## Iniciar el backend
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```
La API queda en `http://localhost:8000` y la documentación interactiva en `http://localhost:8000/docs`. La base SQLite se crea automáticamente en `backend/fintrack.db`.

Para despliegues, define `FINTRACK_SECRET` con una clave aleatoria privada. `FINTRACK_DB` permite cambiar la ruta de la base, y `FRONTEND_ORIGINS` admite una lista de orígenes separados por coma.

## Iniciar Angular
En otra terminal:
```powershell
cd frontend
npm install
npm start
```
Abre `http://localhost:4200`. Crea una cuenta desde la pantalla de acceso. Los datos se asocian a la cuenta y quedan guardados en SQLite.

## Estructura
- `backend/main.py`: API, validaciones, autenticación, consultas y persistencia.
- `frontend/src/app`: pantallas, estilos y lógica de la interfaz.

La API contempla errores de validación, credenciales, sesiones y persistencia con respuestas claras. La contraseña se almacena con hash y las rutas de datos requieren token de sesión.

