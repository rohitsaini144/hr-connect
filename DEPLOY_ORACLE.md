# Deploying HR Connect on an Oracle Cloud "Always Free" server

**Status: written from Oracle's and Docker's public documentation and static checks. Never run on a real Oracle server by the author.** Do the first deploy as a rehearsal against your practice Supabase project.

## How the parts fit
```
Browser --https--> Oracle server (public IP, ports 80 and 443)
                     Caddy  -- gets and renews the HTTPS certificate by itself
                       |
                       v   (inside the server only)
                     HR Connect app (gunicorn, port 8000)
                       |
                       v
                     Supabase  (all data and all passwords)
```
- The server holds **no data**. If it is lost, you build a new one in about 30 minutes and nothing is lost.
- HTTPS is required: the app refuses to start in production mode without secure cookies, and those only work over HTTPS.
- Two firewalls must both allow ports 80 and 443: Oracle's **Security List** (in the console) and the server's own **iptables**. Missing either one gives "site cannot be reached".

## What Oracle Always Free gives (from Oracle's page, read on 18 Dec 2026)
| Item | Limit |
|---|---|
| AMD "Micro" servers (`VM.Standard.E2.1.Micro`) | up to 2, small (about 1 GB memory) |
| Ampere A1 (ARM) servers | in total 2 OCPUs and 12 GB memory |
| Boot disks | 47 GB each minimum, 200 GB total |

Either type works with these files. Do not allocate more than the limits: Oracle disables servers above them.

## Risks to know before company use
1. **Idle reclaim.** Oracle's page says idle Always Free servers may be reclaimed. A server counts as idle when, over 7 days, CPU (95th percentile) is below 20% **and** network use is below 20% (and memory below 20% on A1). A small HR tool will look idle. I could not confirm from Oracle's page whether upgrading to Pay As You Go stops this. Ask Oracle, or keep this for a trial.
2. **No promise of service.** Free capacity and limits can change (the A1 allowance has been reported cut in 2026).
3. **One server.** If it stops, the site is down until you rebuild it. Set an uptime alert on `/healthz`.
4. **Updates are your job.** Run `sudo apt update && sudo apt upgrade -y` about monthly and reboot when asked.
5. **1 GB servers are tight.** These files use 1 worker and add 2 GB swap. It works for a small team, not many users at once.

## Step by step
**1. In the Oracle console, once**
1. Create an instance. Image: **Ubuntu 22.04 or 24.04**. Keep "assign a public IPv4 address" on. Download the SSH private key file when asked and keep it safe.
2. Open ports: Networking > Virtual cloud networks > your network > your subnet > **Security List** > Add Ingress Rules. Add two rules, one for TCP destination port **80** and one for **443**, both with source `0.0.0.0/0`.
3. Write down the instance's **public IP**.

**2. Give the server a name**
- With a domain: add an **A record** `hrconnect.yourcompany.com` pointing at the public IP. Wait a few minutes.
- Without a domain: use your IP with dashes plus `.sslip.io`. IP `129.146.10.20` becomes `129-146-10-20.sslip.io`. Fine for a trial, use a real name for the company.

**3. Connect from your Windows computer (PowerShell)**
```
ssh -i C:\path\to\your-oracle-key.key ubuntu@YOUR_PUBLIC_IP
```
If Windows says the key file is "too open": `icacls C:\path\to\your-oracle-key.key /inheritance:r /grant:r "$($env:USERNAME):R"`

**4. Get the code onto the server (private GitHub repository)**
```
ssh-keygen -t ed25519 -f ~/.ssh/hrconnect_deploy -N ""
cat ~/.ssh/hrconnect_deploy.pub
```
Copy the printed line. In GitHub: your repository > Settings > **Deploy keys** > Add deploy key. Paste it and leave "Allow write access" **off**. Then:
```
git clone git@github.com:YOUR_GITHUB_NAME/hr-connect.git
cd hr-connect
git config core.sshCommand "ssh -i ~/.ssh/hrconnect_deploy -o IdentitiesOnly=yes"
```
(If asked "Are you sure you want to continue connecting", type `yes`.)

**5. Install Docker and open the server firewall (once)**
```
bash deploy/oracle/setup.sh
exit
```
Log in again with the same `ssh` command from step 3.

**6. Fill in the settings**
```
cd ~/hr-connect/deploy/oracle
cp .env.example .env
python3 -c "import secrets;print(secrets.token_hex(32))"
nano .env
```
Paste your real values (the file explains each line). Use the long text from the third command for `HRC_SECRET_KEY`. In nano: Ctrl+O, Enter, Ctrl+X.

**7. Start**
```
docker compose up -d --build
docker compose ps
docker compose logs --tail 50 app
```
The first build takes 5 to 15 minutes on a small server. `docker compose ps` should show both services running, and `app` as healthy.

**8. Check**
```
docker compose exec app python manage.py check
```
Every line should say OK, except "only one Super Admin" until you add a spare. Then open `https://YOUR_NAME/healthz` in a browser. It must show `{"status":"ok"}`. Then open `https://YOUR_NAME` and sign in.

New Supabase project with no users yet? Create the first Super Admin:
```
docker compose exec app python manage.py create-superadmin
```

## Everyday commands (run in `~/hr-connect/deploy/oracle`)
| Need | Command |
|---|---|
| Update to the newest code | `cd ~/hr-connect && git pull && cd deploy/oracle && docker compose up -d --build` |
| See what happened | `docker compose logs --tail 100 app` |
| Restart | `docker compose restart` |
| Stop | `docker compose down` |
| Reset a password | `docker compose exec app python manage.py reset-password USERNAME` |

## When something fails
| Sign | Likely cause | Fix |
|---|---|---|
| Browser: "site cannot be reached" | A firewall is closed | Check the Security List rules (step 1.2). On the server: `sudo iptables -L INPUT -n --line-numbers` should show ACCEPT for 80 and 443 before any REJECT. |
| Browser: certificate error | The name does not point at the IP yet, or port 80 is closed | Check the A record with `nslookup YOUR_NAME`. Then `docker compose logs caddy`. |
| `\r: command not found` | The script has Windows line endings | `sed -i 's/\r$//' deploy/oracle/setup.sh` and run it again. |
| `app` keeps restarting | A wrong setting. The app refuses unsafe settings on purpose. | `docker compose logs --tail 50 app`. The message says which line. |
| `failed to resolve host ...pooler.supabase.com` | The server cannot find Supabase | Check `DATABASE_URL`. This is the Session pooler string, not the direct one. |
| Build is killed or very slow | Out of memory | `free -m`. Make sure swap exists (setup.sh adds 2 GB). |
| `permission denied ... docker.sock` | The docker group is not active yet | Log out and in again. |
