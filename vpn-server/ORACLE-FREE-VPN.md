# Apna FREE US VPN (Oracle Cloud Free Tier) → Rare Cash

Kharcha: **₹0** (Oracle "Always Free"). Time: ~20-30 minute, sirf ek baar.
Result: tumhara apna US server + ek `.conf` file jo Rare Cash ke built-in VPN mein lagegi.

> ⚠️ Cloud server ka IP "datacenter IP" hota hai. Instagram/TikTok/Vyro kabhi-kabhi aise IP pehchaan lete hain
> (reach kam ya verification). Shuru ke liye theek hai; ek hi IP fix rakho, baar baar mat badlo.

---

## Step 1: Oracle account (card sirf verification ke liye)

1. https://www.oracle.com/cloud/free/ → **Start for free**
2. Details bharo. **Home Region mein US chuno**: `US East (Ashburn)` ya `US West (Phoenix)`.
   **Ye baad mein badal nahi sakta**, isliye dhyan se US hi chuno.
3. Card verification (chhota sa hold aata hai, wapas ho jaata hai). "Always Free" cheezon ka paisa nahi katta.

## Step 2: Server (VM) banao

1. Oracle Console → ☰ Menu → **Compute → Instances → Create instance**
2. **Name:** `rarecash-vpn`
3. **Image:** "Change image" → **Canonical Ubuntu 22.04** (ya 24.04)
4. **Shape:** "Change shape" → **VM.Standard.E2.1.Micro** (Always Free-eligible likha hoga)
   (Ampere A1 bhi free hai par aksar "out of capacity" aata hai)
5. **Networking:** default rehne do, **"Assign a public IPv4 address" = Yes**
6. **Add SSH keys:** **"Generate a key pair for me"** → **Save private key** (file download hogi, sambhal ke rakho)
7. **Create** → 1-2 minute mein "Running". Instance page pe **Public IP address** note karo (jaise `129.146.x.x`).

## Step 3: VPN ka port kholo (zaroori!)

1. Instance page → **Primary VNIC** section mein **Subnet** link pe click
2. **Security Lists → Default Security List** → **Add Ingress Rules**
3. Bharo:
   - Source CIDR: `0.0.0.0/0`
   - IP Protocol: **UDP**
   - Destination Port Range: `51820`
4. **Add Ingress Rules**

## Step 4: Server mein ghuso (Windows PowerShell se)

Start menu → **PowerShell** kholo. Pehle key file ki permission theek karo (path apna daalo):

```powershell
$key = "$env:USERPROFILE\Downloads\ssh-key-2026-11-29.key"
icacls $key /inheritance:r
icacls $key /grant:r "$($env:USERNAME):(R)"
ssh -i $key ubuntu@129.146.x.x
```
("Are you sure you want to continue connecting?" aaye to `yes` likho)

## Step 5: Ek command, VPN ready

Server ke andar ye chalao:

```bash
curl -fsSL https://raw.githubusercontent.com/Fardin99200/Fardin99200/claude/happy-goodall-bnoyd8/vpn-server/setup-wireguard.sh | sudo bash
```

1-2 minute mein end mein `[Interface] ... [Peer] ...` wali **config** print hogi (do lines ke beech).
**Poori config copy karo.** (Kisi ko mat dena.)

Kabhi dobara chahiye: `sudo cat /root/rarecash-us.conf`
Doosre device ke liye nayi config: `curl -fsSL <upar wala link> | sudo bash -s -- laptop`

## Step 6: Rare Cash mein lagao

1. Rare Cash → **Settings → VPN (built-in)**
2. **Naam:** `us-oracle`
3. "…ya config yahan paste karo" mein config **paste** → **＋ Server save karo**
4. **Connect** → upar button pe **"VPN US"** aana chahiye ✅
5. (Optional) **VPN guard** ON karke countries mein `US` rakho: VPN gira to bot khud ruk jayega

---

## Kuch galat ho to

| Problem | Hal |
|---|---|
| Rare Cash "VPN server se connect nahi hua" | Step 3 (UDP 51820) check karo; server pe `sudo systemctl status wg-quick@wg0` |
| `ssh: Permission denied` | user `ubuntu` hai (Ubuntu image), key ka path sahi do |
| "UNPROTECTED PRIVATE KEY FILE" | Step 4 ke `icacls` commands chalao |
| "Out of capacity" | E2.1.Micro shape lo, ya thodi der baad try karo |
| Server band ho gaya | Oracle bahut kam use wale free servers kabhi reclaim kar leta hai; console se Start karo, ya naya bana ke script dobara chalao (nayi config Rare Cash mein daalni hogi) |
