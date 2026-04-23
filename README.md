# IT Support Backend

Detta projekt har nu en separat backend i `app.py` utan att frontend i `index.html` har ändrats.

## Starta

```bash
python3 app.py
```

Servern kör på `http://127.0.0.1:8000`.

## Demo-inloggning

- användare: `admin`
- lösenord: `admin`

## API

### Hälsa

```bash
curl http://127.0.0.1:8000/health
```

### Logga in som konsult

```bash
curl -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin","password":"admin"}'
```

### Skapa konsult

```bash
curl -X POST http://127.0.0.1:8000/api/consultants/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Ny Konsult","email":"ny@konsult.se","password":"hemligt"}'
```

### Lista konsulter

```bash
curl http://127.0.0.1:8000/api/consultants
```

### Skapa bokning

```bash
curl -X POST http://127.0.0.1:8000/api/bookings \
  -H "Content-Type: application/json" \
  -d '{
    "consultantName":"Admin",
    "customerName":"Test Kund",
    "customerEmail":"kund@example.com",
    "issue":"Datorn startar inte",
    "date":"Mån 20 Maj",
    "time":"08:30"
  }'
```

### Lägg till tillgänglighet

Byt ut `<TOKEN>` mot token från login-svaret.

```bash
curl -X POST http://127.0.0.1:8000/api/consultants/me/availability \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <TOKEN>" \
  -d '{"date":"Mån 20 Maj","times":["08:30","09:15"]}'
```

### Visa egna bokningar

```bash
curl http://127.0.0.1:8000/api/consultants/me/bookings \
  -H "Authorization: Bearer <TOKEN>"
```

### Visa egen tillgänglighet

```bash
curl http://127.0.0.1:8000/api/consultants/me/availability \
  -H "Authorization: Bearer <TOKEN>"
```
