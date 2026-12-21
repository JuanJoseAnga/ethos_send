"""Identidad y acceso (inicio de sesión multiempresa).

Adaptación a Flask + SQLite del módulo `identidad` de Nexus (agentic-rag):

  - contraseñas con argon2id                                  -> contrasenas.py
  - JWT de acceso RS256 (15 min) + refresco opaco con rotación  -> testigos.py, servicio.py
  - base de control (empresas, usuarios, membresías, refrescos)  -> control.py, repositorio.py
  - rutas /api/v1/auth/*, /api/v1/publico/marca, JWKS            -> rutas.py
  - guardas de Flask (`exigir`, puerta global de /api)           -> seguridad.py
  - mapa único de roles a permisos                               -> permisos.py

Superficie pública: `rutas.bp`, `seguridad.exigir`, `seguridad.instalar` y `servicio`.
"""
