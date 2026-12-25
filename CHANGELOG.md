# Changelog

All notable changes to this project are documented in this file.

## [2026.12.007] — 2026-12-25

### 🛠 Correctifs
- **Date de fin de mandat** — l'enregistrer dans « Mon organisation » provoquait une erreur 500, puis empêchait tous les membres d'ouvrir l'application. La date est maintenant enregistrée et affichée.
- **Saisies invalides** — une date, un mois, un nombre ou un email incorrect donne un message lisible au lieu d'une erreur 500. Un test automatique envoie des valeurs invalides dans chaque champ de toutes les routes de l'API.
- **Date d'accès d'un compte extérieur** — une date sans heure est acceptée ; une date avec fuseau horaire est convertie en UTC.
- **Mon profil** — un nom vide ou un email invalide est refusé.
- **API** — pour une saisie refusée (422), `detail` est maintenant un texte ; la liste des erreurs est dans `errors`.

### 🔒 Sécurité
- **Messages d'erreur** — une saisie refusée n'est plus renvoyée dans la réponse : elle pouvait contenir un mot de passe.

## [2026.12.006] — 2026-12-25

### 🛠 Correctifs
- **Retour d'un membre retiré** — il peut être réinvité avec la même adresse, seul ou dans une invitation en masse. Auparavant, l'inscription était refusée (« Cet email existe déjà »).
  - Il retrouve son compte et son historique (heures, réunions, PV). Son nom, son mot de passe et ses droits viennent de la nouvelle inscription ; son MFA est à reconfigurer et il ne redevient pas administrateur.
  - Si l'invitation ne donne pas le coffre, son ancien accès reste, avec son ancien mot de passe du coffre, sauf si la clé a été changée depuis.
  - Une adresse déjà utilisée dans une autre organisation de la même instance reste refusée.

### 🔒 Sécurité
- **Invitations d'un membre retiré** — celles encore en attente sont annulées au retrait. ⚠️ La mise à jour annule aussi celles des membres déjà retirés : créez une nouvelle invitation pour les faire revenir.

## [2026.12.005] — 2026-12-25

### 🔒 Sécurité
- **Changement de mot de passe** — toutes les autres sessions du compte sont fermées, sur tous les appareils. La session qui fait le changement reste ouverte. Auparavant, une session déjà ouverte restait valable jusqu'à son expiration (24 h par défaut).
- **Ancien mot de passe** — 10 essais erronés au plus par quart d'heure et par compte lors d'un changement.
- **Démo** — la remise à zéro quotidienne ferme aussi les sessions ouvertes.

### 🛠 Correctifs
- **Mon profil** — le formulaire n'est plus vide après un rechargement de la page.

## [2026.12.004] — 2026-12-25

### ✨ Ajouts
- **Changer la clé du coffre** — un membre du bureau peut remplacer la clé dans « Mon organisation », coffre déverrouillé. Tous les PV sont rechiffrés dans son navigateur avec une nouvelle clé, puis remplacés en une seule opération : si un PV ou un accès change entre-temps, rien n'est modifié. À faire si des PV ont été partagés avec une version antérieure à 2026.12.003, ou au départ d'un membre.
  - Chaque autre membre reçoit un nouveau code, qui remplace son mot de passe du coffre. Le membre du bureau garde son mot de passe et reçoit une nouvelle clé de récupération.
  - Les invitations en attente et les autres clés de récupération n'ouvrent plus le coffre.
  - Une copie des PV faite avant le changement (sauvegarde de la base comprise) reste lisible avec l'ancienne clé.
  - Indisponible sur la démo publique, qui restaure ses accès chaque nuit.
- **Nouveau code pour un membre** — « Donner le coffre » fonctionne aussi pour un membre qui a déjà un accès mais a perdu son mot de passe ou son code.

### 🛠 Correctifs
- **Clé de récupération à la création du coffre** — elle était créée mais jamais affichée. ⚠️ Si vous n'avez pas noté la vôtre, générez-en une dans « Mon organisation ».
- **Nouveau mot de passe après une récupération** — le formulaire disparaissait avant de pouvoir être rempli.
- **Page des PV** — quand le coffre se verrouille, le déverrouillage est proposé sur place. Le texte en cours de saisie est conservé.
- **PV et accès au coffre** — le serveur refuse ce qui est chiffré avec une clé remplacée, par exemple depuis un onglet resté ouvert.

## [2026.12.003] — 2026-12-24

Corrections issues de la revue complète de décembre 2026. ⚠️ Ne pas installer les versions 2026.11.015 à 2026.12.002 avec Docker : leur image ne démarre pas correctement. Passer directement à celle-ci.

### ⚠️ À savoir avant la mise à jour
- **Liens de partage** : les anciens liens de PV sont fermés. Partager de nouveau les PV encore utiles.
- **Salariés** : le rôle « salarié » n'ouvre plus les réunions ni les PV. Les droits personnalisés de ce rôle sont remis aux nouvelles valeurs par défaut.
- **Membres sans accès au coffre** : une personne qui a rejoint la délégation sans recevoir la clé l'obtient par « Donner le coffre » (Paramètres de l'organisation).
- **Clé de récupération** : une clé créée par un membre du bureau autre que le créateur du coffre doit être générée de nouveau.
- **Démo publique** : ajouter `SD_MFA_EXEMPT_ORGS=demo` au `.env`, sinon les comptes du bureau de la démo devront activer le MFA.
- **Mise à jour depuis le panneau** : lancée par une version antérieure, elle peut afficher « échec » alors que la nouvelle version est installée. Vérifier le numéro en bas de page.

### ✨ Ajouts
- **Codes de secours MFA** — 10 codes à usage unique sont remis à l'activation du MFA et remplacent le code du téléphone à la connexion. Ils se régénèrent dans Paramètres du compte.
- **Changement de téléphone** — un compte peut réinitialiser son MFA lui-même (mot de passe + code). Un administrateur peut réinitialiser celui d'un membre. En dernier recours, sur le serveur : `docker compose exec backend python scripts/reset_mfa.py <email>`.
- **Donner le coffre** — un membre du bureau ayant ouvert le coffre peut en transmettre l'accès à un délégué qui ne l'a pas.

### 🔒 Sécurité
- **Partage de PV** — chaque lien a sa propre clé et ne contient que les sections partagées, figées au moment du partage. Un PV remis en brouillon ferme ses liens.
- **Droits** — les salariés n'ont plus que l'affichage, le contact, les informations légales, la conformité et la liste des délégués. Un PV validé n'est modifiable que par son auteur, le bureau ou un administrateur. Le dernier administrateur ne peut plus être rétrogradé.
- **Adresse IP du client** — déterminée par nginx seul, à partir de proxys reconnus. Les limites de tentatives s'appliquent de nouveau par personne, avec une limite supplémentaire par compte.
- **Contrôle d'accès** — le MFA obligatoire et l'accès direct au backend sont vérifiés sur le chemin réel de la requête.

### 🛠 Correctifs
- **Image Docker** — le backend embarque de nouveau les migrations, les scripts et la version ; les fichiers locaux et les tests en sont exclus.
- **Migrations** — une base neuve est marquée à jour à sa création, et `alembic upgrade head` reconnaît une base créée par l'application sans historique. Les deux cas échouaient.
- **Application de bureau** — elle n'est plus bloquée par des erreurs 403.
- **Coffre** — la clé de récupération fonctionne, et un nouveau membre reçoit bien l'accès au coffre en rejoignant la délégation.
- **Lecture d'un PV partagé** — le champ acceptait 8 caractères pour un code de 12.
- **Réunions** — une réunion qui a un PV ne peut plus être supprimée. Les PV déjà orphelins sont rattachés à une réunion de remplacement.
- **Mise à jour** — la première sauvegarde d'une version n'est plus écrasée, un échec est signalé et n'est plus relancé en boucle.

### 🧪 Tests
- Nouveau contrôle CI : construction des images Docker, démarrage, migrations et chaîne nginx → backend.
- Le test du rapport annuel ne dépend plus de la date du jour.

### 📝 Documentation
- README, THREAT-MODEL et `.env.example` : codes de secours, réinitialisation du MFA, chaîne de proxys, variables manquantes.

## [2026.12.002] — 2026-12-10

Suite de l'audit externe de décembre 2026.

### 🔒 Sécurité — registre sécurité/santé (L.414-14)
- **Auteur lié au hash (CODE-01)** — l'identité de l'auteur (`actor_id`, `actor_name`) et l'organisation (`org_id`) font désormais partie du contenu haché de chaque événement. La vérification compare ces valeurs aux colonnes de l'événement : réattribuer un événement est détecté (`attribution_ok`). Les événements antérieurs restent valides et sont comptés à part (`attribution_legacy_unbound`). Même contrôle dans la page publique `/verify`.
- **Pas de branche concurrente (CODE-02)** — migration `20261210_0025_register_chain_unique_link` : index unique `(organization_id, prev_hash)`, un second ajout concurrent échoue au lieu de bifurquer la chaîne. Sur PostgreSQL, la ligne de l'organisation est verrouillée avant la lecture du dernier maillon.
- **Horodatage vérifié (CODE-03)** — le jeton RFC 3161 de chaque sceau est vérifié avec `openssl ts` : empreinte = SHA-256 du manifeste, et signature de l'autorité quand elle est reconnue (`SD_TSA_CAFILE`, défaut certifi). L'écran du registre distingue la cohérence interne et l'« horodatage externe » (vérifié / empreinte conforme / ne correspond pas / aucun jeton).

### 🔒 Sécurité — authentification et isolation
- **MFA obligatoire pour les comptes privilégiés (SEC-03)** — un administrateur ou un membre du bureau (président, vice-président, secrétaire) sans TOTP n'a plus accès qu'à son profil et à l'activation du MFA (403 + en-tête `X-MFA-Setup-Required` ailleurs). Le frontend le redirige vers Paramètres du compte avec un message explicatif (5 langues). Un compte privilégié ne peut plus désactiver son MFA. Réglages : `SD_REQUIRE_PRIVILEGED_MFA` (défaut `1`, `0` dans l'application de bureau mono-poste) et `SD_MFA_EXEMPT_ORGS` (ex. `demo` pour la démo publique).
- **Test d'isolation entre organisations sur toutes les routes (P0)** — `test_org_isolation_all_routes.py` appelle chaque route à identifiant avec les ressources d'une autre organisation, et chaque route de liste, avec un marqueur unique ; toute réponse 2xx, fuite ou modification fait échouer le test. Une nouvelle route à paramètre fait échouer le test tant qu'elle n'est pas couverte. Aucune fuite trouvée.

### 🛠 Correctifs
- **Crédit d'heures (L.415-5)** — le résumé mensuel n'utilise plus un forfait de 20 h par délégué : il compare les heures de toute la délégation au crédit collectif légal (crédit hebdomadaire × jours du mois / 7, arrondi à la demi-heure). Délégués libérés (≥ 250 salariés) : pas de crédit affiché. Tableau de bord et page Heures mis à jour.
- **Docker Compose** — version par défaut alignée (2026.12.002), healthchecks backend et frontend (le frontend attend un backend sain), limites CPU/mémoire surchargeables, domaines Traefik configurables via `SD_TRAEFIK_RULE` (défaut inchangé).

### 📝 Documentation
- THREAT-MODEL : liaison de l'auteur, concurrence, vérification des horodatages, et rappel qu'un horodatage RFC 3161 n'est pas une signature du chef de service.

## [2026.12.001] — 2026-12-09

### 🗑️ Retrait
- **Module « Élections » supprimé** — l'audit externe de décembre 2026 (constat SEC-04 et verdict juridique « NO GO ») rappelle que les instructions de l'ITM imposent un scrutin secret à l'urne pour les élections sociales (L.413-1 à L.413-6), et que le secret du vote électronique n'a pas été validé par un audit indépendant. Le module est retiré entièrement : routes `/api/elections`, modèles, schémas, page frontend, affiche PDF, navigation, module activable, droits RBAC et traductions (FR, EN, DE, PT, LB).
- **Migration `20261209_0024_drop_elections`** — supprime les tables `elections`, `election_candidates`, `election_ballots`, `election_vote_tallies` (et `election_votes` si elle subsiste), le type ENUM PostgreSQL `electionstatus`, les lignes `elections` de `role_permissions` et l'entrée `elections` des modules activés. ⚠️ Les données d'élection sont définitivement supprimées (sauvegarde `.db.pre-<version>` automatique avant mise à jour).
- **Protection L.415-10** — la page ne liste plus que les membres de la délégation (les candidats étaient issus du module élections).
- **Données de démo** — plus d'élection d'exemple.

### 🔧 Modifié
- **Cockpit de conformité** — l'obligation « Renouvellement de la délégation » (L.413-2) est conservée comme rappel calendaire (clé `renewal`, auparavant `elections`) et précise que le scrutin se fait à l'urne selon les instructions de l'ITM. Le rappel email ne dépend plus d'une élection enregistrée : il est envoyé pendant la fenêtre légale de l'année de fin de mandat, et cesse dès que la date de fin de mandat est mise à jour.
- **Documentation** — README (EN/FR/DE/LB), THREAT-MODEL, SECURITY, registre RGPD (EN/FR/DE/LB) et notices desktop mis à jour.

## [2026.11.016] — 2026-11-28

### 🚀 Performance
- **Accélération de la suite de tests backend** — schéma créé une fois par session pytest, tables vidées à chaque test dans l'ordre compatible avec les clés étrangères, suppression de la fixture locale redondante de `test_rbac_routes`, durée locale ~23 min → ~2 min 30, aucun test supprimé ni ignoré.

## [2026.11.015] — 2026-11-28

### 🔒 Sécurité
- **`SD_TEST_MODE` / `SD_PRODUCTION`** — le backend refuse de démarrer en mode test quand `SD_PRODUCTION=1` et inversement. bcrypt et Argon2id sont isolés derrière ce garde ; les paramètres de hachage coûteux sont réservés au mode test uniquement.
- **Garde `SD_PRODUCTION=1` dans `docker-compose`** — activation explicite pour les déploiements, empêchant un démarrage accidentel en mode test.

### 🛠 Correctifs
- **Centralisation de la version** — `VERSION` est la source unique ; le frontend, le backend et les manifests sont synchronisés automatiquement.
- **Correctifs Docker** — builds backend/frontend réparés, `nginx.conf` et `vite.config.ts` alignés.
- **CHANGELOG `.011`–`.014`** — doublons supprimés, entrées `.013` et `.014` réécrites à partir du git log.

### 📝 Documentation
- **Règles nftables Cloudflare** — documentation des chaînes `DOCKER-USER` et des règles de filtrage dans `doc/`.

## [2026.11.012] — 2026-11-27

### 🔒 Sécurité
- **Anti-spoofing `CF-Connecting-IP`** — Traefik supprime désormais l'en-tête `CF-Connecting-IP` fourni par le client (middleware `sd-strip-cf`). Seul Cloudflare ajoute cet en-tête légitimement, empêchant un client accédant directement à l'origin (contournant Cloudflare) de falsifier son adresse IP. Sans ce correctif, le spoofing de `CF-Connecting-IP` permettait de contourner le middleware `reject_direct_access` du backend.
- **Tests proxy** — ajout de `TestProxySecurity` vérifiant le comportement du middleware `X-Real-Client-IP` (403 sans header, exempté `/api/health`).

### 🔧 Correctif
- **Alignement versions frontend** — `Footer.tsx` et `VersionCheck.tsx` alignés sur `2026.11.011` → `2026.11.012`.
- **Retrait IP de l'origin** — l'adresse IP de l'origin a été retirée du CHANGELOG `.012` et bloquée via nftables DOCKER-USER (port 443 uniquement depuis Cloudflare).

## [2026.11.011] — 2026-11-27

### 🔒 Sécurité
- **Clé AES non nulle** — `_aes_key()` refuse désormais le démarrage avec une clé vide/nulle (`RuntimeError`). Accepte hex ≥ 64 chars (décodage des 64 premiers octets) ; hex court ou non-hex passe par SHA-256 pour garantir 32 octets exactement.
- **Gardien clé JWT** — refus du démarrage si `SD_SECRET_KEY` est absent, court (<32 caractères) ou égal à une valeur d'exemple connue.
- **Validation mot de passe** — bcrypt refuse explicitement > 72 octets (pas de troncation silencieuse).
- **Exemption `/api/health`** — le middleware `reject_direct_access` ne bloque plus `/api/health` (check de santé public).
- **Preservation `SD_SECRET_KEY`** — fixture `clean_env` des tests conserve la variable d'environnement `SD_SECRET_KEY` pour l'import de `main.py`.

### 🔧 Correctif
- **CI tests** — injection `SD_TEST_MODE` dans `.github/workflows/tests.yml`, timeouts ajustés.
## [2026.11.006] — 2026-11-25

### 🔒 Sécurité
- **Rate-limit par IP réelle derrière Traefik** — le pair direct de nginx (Traefik) avait le même compteur pour tous les clients. Nginx complète désormais l'en-tête `X-Forwarded-For` (append au lieu d'écraser) ; le backend lit la dernière valeur de la chaîne → IP réelle du client. Chaque client a sa propre clé de rate-limit, une rafale de tentatives ne bloque plus les connexions de toute l'instance.

## [2026.11.004] — 2026-11-24

### 🔒 Sécurité
- **Résultats d'élection protégés** — `GET /elections/{id}/results` renvoie maintenant **403** quand le scrutin n'est pas clôturé (message en français). Les totaux par candidat et les répartition de sièges ne sont plus accessibles pendant la phase de vote, empêchant les résultats en temps réel d'influencer les votants restants. Ajout du test `test_results_blocked_before_close`.

## [2026.11.007] — 2026-11-26

### 🔒 Sécurité — Élections
- **Séparation lecture/écriture des routes de vote** — `GET /api/elections/{id}/results` ne retourne plus que les totaux (lecture) ; `POST /api/elections/{id}/vote` est la seule route en écriture. Un token sans scope `elections:write` est refusé (403) sur les opérations de vote, même s'il peut lire les résultats.

## [2026.11.008] — 2026-11-26

### 🔧 Build
- **Format VERSION corrigé pour PyInstaller** — le build PyInstaller attend `NNN.NN.NNN` ; le fichier `VERSION` est maintenant `2026.11.008` (3 segments, pas de suffixe). Le frontend (`VersionCheck.tsx`, `Footer.tsx`, `package.json`) est synchronisé.

## [2026.11.009] — 2026-11-27

### 🔒 Sécurité — SMTP
- **Chiffrement AES-256-GCM des mots de passe SMTP** — les `smtp_password` stockés en base sont maintenant chiffrés avec la clé d'instance (`AES-256-GCM`). La migration `20261127_0010_encrypt_smtp` chiffre les mots de passe plaintext existants. L'application déchiffre au démarrage et au POST `/api/instance/smtp-test`.

### 🔧 Build
- **Synchronisation des références de version** — `package.json`, `VersionCheck.tsx`, `Footer.tsx`, `README.md` et `dist/` sont mis à jour vers `2026.11.009`.

## [2026.11.010] — 2026-11-27

### 🔧 Dépendances
- **Dépendance `cryptography` manquante ajoutée** — `backend/app/services/updates.py` utilise `cryptography` pour le déchiffrement SMTP ; ajoutée à `requirements.txt`.

## [2026.11.013] — 2026-11-27

### 🛠 Correctifs CI/CD
- **`frontend/nginx.conf`** — ajout de `wasm-unsafe-eval` à la CSP (correction du crash du démo WebAssembly).
- **`.github/workflows/desktop-build.yml`** — ajout de l'en-tête `X-Real-Client-IP` à tous les appels `curl`/`Invoke-WebRequest` du smoke test bureau.
- **`.github/workflows/desktop-build.yml`** — correction de la condition de course : le smoke test attend désormais que `url.txt` soit non vide avant de continuer.

### 🔧 Métadonnées
- **`VERSION`**, **`backend/app/core/version.py`**, **`frontend/index.html`**, **`frontend/package.json`**, **`frontend/src/components/Footer.tsx`**, **`frontend/src/components/VersionCheck.tsx`** — passage à la version 2026.11.013.

## [2026.11.014] — 2026-11-27

### 🛠 CI/CD
- **`.github/workflows/desktop-build.yml`** — ajout de la permission `contents: write` (correction de l'upload de la release).

### 🔧 Métadonnées
- **`VERSION`**, **`backend/app/core/version.py`**, **`frontend/index.html`**, **`frontend/package.json`**, **`frontend/src/components/Footer.tsx`**, **`frontend/src/components/VersionCheck.tsx`** — passage à la version 2026.11.014.

## [2026.11.003-c1] — 2026-11-08

- **correctif migration** : `20261108_0021_rbac` rendue idempotente (inspecteur SQLAlchemy) — `create_all()` au démarrage ne provoque plus d'erreur sur colonnes/tables dupliquées.

## [2026.11.003] — 2026-11-08

### 🔒 RBAC — Droits d'accès basés sur les rôles
- **Matrice rôles × modules** (Paramètres → Droits d'accès) : niveau `Aucun / Lecture / Écriture` par org/role/module. L'administrateur a toujours l'écriture. Bouton « Rétablir les valeurs par défaut » qui réinjecte les permissions du profil (`default_permissions`).
- **Types de compte** : `delegation`, `salarie_designe` (salarié désigné pour activités), `rh` (service RH), `itm` (inspecteur), `police`. Les comptes extérieurs sont nominatifs, expiration obligatoire, lecture au maximum, jamais meetings/PV.
- **Expiration des accès** : `access_expires_at` vérifié à chaque requête ; compte expiré → 401. Rôles extérieurs : expiration forcée, jamais réinitialisable.
- **Migration Alembic `20261108_0021_rbac`** : table `role_permissions` (PermissionMatrix), initialisation automatique via `init_default_permissions`.
- **Instances délégué seul** (`sst`, `egalite`, `egalite,sst`) : le créateur est délégué + admin (pas de président) ; en `egalite,sst` il choisit son domaine ; délégation invitée en lecture par défaut.
- **Invitations extérieures** : compte nominatif avec `account_type`, expiration obligatoire, révocation immédiate.
- **Page Droits d'accès** : matrice éditable dans Paramètres.
- **`GET /api/instance`** (public) : retourne `profile` et `domains` (liste triée de domaines de délégués).

## [2026.11.002-c4] — 2026-11-07

- **correctif API** : `GET /api/admin/updates` renvoie désormais une section `applier` lue depuis `update-applier.json`, avec les clés `installed`, `seen_at`, `applied`, `applied_at`, `result`, `running`, `running_at` (aligné sur Cohors).
- **correctif bug** : `_upd_state()` lisait `seen_at` depuis le fichier de demande au lieu de `update-applier.json` — corrigé.
- **tolérance frontend** : la page Updates utilise `?.` sur `state.applier` pour éviter le crash si un backend plus ancien ne renvoie pas `applier`.
- **types TypeScript** : `UpdateApplier` aligné sur le schéma réel (nombres pour les timestamps, `string` pour `applied`/`result`/`running`).
- **correctif build** : `formatDate` accepte désormais `number | string | null` pour les timestamps applier.

## [2026.11.001] — 2026-11-07

### 🧩 Instance profile — module filtering par déploiement

- **Variable d'environnement `SD_INSTANCE_PROFILE`** : le déploiement peut limiter les modules exposés aux profils `dp` (tous les modules), `sst` (santé-sécurité uniquement), `egalite` (égalité uniquement) ou `sst,egalite` (combinaison).
- **Démarrage protégé** : `assert_instance_profile_valid()` refuse le démarrage si `SD_INSTANCE_PROFILE` contient une valeur non reconnue (absent = `dp` par défaut).
- **Filtrage des modules** : les profils `sst` et `egalite` masquent meetings, élections, consultations, workforce_stats, notices, compliance, contact ; le tableau de bord reste accessible. Modules exposés : time_tracking, delegate_activities (domaine(s) du profil), legal (formation + protection) ; `sst` et `egalite,sst` exposent aussi `safety_register`.
- **Gardes d'accès 403/400** : les routes `meeting`, `minute`, `vault`, `share` refusent (403) si le profil ne contient pas `meetings` ; les routes `/safety-register*` refusent si le profil n'inclut pas `safety_register` ; les domaines hors profil refusent activités, désignation, invitations en 400 ; un PUT de modules hors profil → 400.
- **Migration Alembic `20260801_0019`** : pour les organisations existantes avec `enabled_modules` non NULL, la migration ajoute automatiquement `meetings` à toute liste et `safety_register` si `legal` était présent.
- **Navigation frontend** : la barre de navigation, le tableau de bord et la page Organisation filtrent dynamiquement les entrées selon le profil d'instance.
- **i18n** : traductions ajoutées pour les libellés du profil d'instance dans les 5 langues (fr, en, de, pt, lb).
## [2026.11.002] — 2026-11-07

### 🔄 Self-update — vérification, demande, application et garde-fous

- **Service de vérification en arrière-plan** (`backend/app/services/updates.py`) : le service consulte les releases GitHub à la cadence configurée ; il ne déclenche **jamais** de mise à jour automatiquement — il dépose un fichier de demande (`update-request.json`) que le service hôte applique.
- **Page d'administration** (`backend/app/routes/updates.py` + `frontend/src/pages/Updates.tsx`) : paramétrage de la cadence, activation de l'auto-appliquer, demande et annulation manuelles ; le bouton 🔎 Check now force une vérification immédiate.
- **Programme hôte + timer** (`deploy/apply-update.py`, `deploy/delegatum-update.service`, `deploy/delegatum-update.timer`) : le service hôte tire la release tarball depuis GitHub, rsync les sources, reconstruit les images Docker, lance Alembic et redémarre les conteneurs. Le timer vérifie toutes les 5 minutes la présence d'une demande.
- **Droits d'accès** (`require_instance_admin` dans `backend/app/core/deps.py`) : seuls les administrateurs d'instance peuvent demander/appliquer (liste `SD_INSTANCE_ADMIN_EMAILS` ou admin mono-organisation).
- **Garde no-build** (`SD_UPDATE_NO_BUILD=1`) : refus de reconstruction des images sur petits serveurs ; les images doivent être déployées pré-construites.
- **Sauvegarde automatique de la base** : avant chaque mise à jour, copie de `.db` en `*.db.pre-<version>` ; conservation des 3 plus récentes par base.
- **Migration Alembic `20260801_0020_self_update_config`** : création de la table `update_config` pour stocker cadence et auto-apply par organisation.

## [2026.09.006] — 2026-09-16

### 🔒 HTTP security headers + Content-Security-Policy

- **Security headers** on every response (`frontend/nginx.conf`): `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.
- **Content-Security-Policy**: `default-src 'self'` with a minimal allowlist — `connect-src https://api.github.com` (release-update banner only), `img-src`/`font-src` allowing `data:`/`blob:` for in-browser previews and exports. No CDN, no third-party runtime code.
- Validated against a live build on the real flows — login, dashboard, safety register + **ITM dossier PDF export**, CSV export, public `/verify` with a genuine integrity dossier, share page, landing: **zero CSP violations**.
- Operators embedding the app or adding external services should extend the allowlist in `frontend/nginx.conf` (documented in [THREAT-MODEL.md](THREAT-MODEL.md)).

## [2026.09.005] — 2026-09-16

### 🔒 Security & documentation hardening (external review follow-up)

- **JWT library**: `python-jose` 3.3.0 (CVE-2024-33663 / CVE-2024-33664, irregular maintenance) replaced by **PyJWT 2.14.0** — same HS256 flow, confined to `app/core/security.py` (token validation behaviour unchanged, full test suite green).
- **bcrypt 4.0.1 → 5.0.0**: bcrypt ≥ 5 no longer silently truncates passwords over 72 bytes (it raises instead). The existing byte-length guards (schema + password route) already covered this; `hash_password` now also refuses > 72 bytes as defence in depth, and boundary tests cover multi-byte passwords (36 × “é” = 72 bytes accepted, 37 rejected everywhere).
- **Shared-minute read code: 8 → 12 characters** (30-symbol Crockford alphabet): ~2^39 → ~2^59. The wrapped DEK lives server-side, so resistance to an offline attack by a hosting administrator is what matters; links created earlier remain valid.
- **New security docs**: [`THREAT-MODEL.md`](THREAT-MODEL.md) — adversaries (including the hosting employer), trust boundaries, what the chained journal does and does not cover, **sealing cadence and off-server seal retention**, known limits; [`SECURITY.md`](SECURITY.md) — coordinated disclosure; [`CONTRIBUTING.md`](CONTRIBUTING.md) — dev setup, tests, conventions.
- **GDPR templates** (`docs/gdpr/`, FR/EN/DE/LB): processing register (Art. 30), retention guidance, DPIA screening/canvas, breach procedure — ready to adapt for a delegation.
- **README**: SQLite/PostgreSQL description made consistent (tech-stack table); LLM build-cost table moved entirely to TOKENS.md; localized READMEs added ([Français](README.fr.md) / [Deutsch](README.de.md) / [Lëtzebuergesch](README.lb.md)); dependency list updated (PyJWT).
- **Documented operational limits**: app-level rate limiting is per-process / in-memory (single worker by default; restarts reset counters) — now stated in THREAT-MODEL and README; the register integrity banner is only an *anchor* when seals are kept off-server.

## [2026.09.004] — 2026-09-16

### 🛡️ Safety register — ITM exports & tamper-evident integrity

- **ITM dossier export**: one click produces the printable register PDF (entries, countersignatures, Art. L.414-14 references, integrity annex) together with the machine-readable **integrity JSON**; a standalone **CSV export** covers the full register (active + voided entries). Designed for inspection by the *Inspection du travail et des mines*.
- **Tamper-evident journal**: every register action (create / countersign / void) is appended to a SHA-256 hash chain (`event_hash = sha256(prev_hash + "|" + payload_json)`) — any later edit or deletion is detectable by recomputation. The register page shows a live integrity banner (chain fingerprint, event count, verification status).
- **Hard delete removed**: entries are no longer deleted but **voided with a mandatory reason** (author while pending, board afterwards, journal-traced) — the record is never lost.
- **Seals + RFC 3161 timestamping**: the board can seal the register at any time (a daily job also seals automatically when new events exist). Each seal freezes {event count, chain fingerprint}, is timestamped by a public RFC 3161 authority (`openssl ts`, DigiCert/Sectigo) and emailed to the board as an external copy.
- **Public verification page** (`/verify`): anyone — the inspectorate included — can drop the integrity JSON and get an in-browser ✅/❌ verdict (chain, register-vs-journal projection, seals); no account required, nothing is sent to the server.
- **Migration `20260801_0018`** (idempotent): journal + seals tables, void columns; pre-existing entries are backfilled into the chain. New `/api/safety-register/...` routes (integrity, exports, seal, void); the old `DELETE` endpoint is gone.
- **Desktop guides updated (FR/EN/DE/LB)**: the Windows and macOS user guides now cover the safety register and the ITM export (printable PDF + integrity JSON + CSV, sealing, public verification page) — the desktop zips attached to this release include the updated guides.

## [2026.09.003] — 2026-09-13

### 🖥️ Delegatum Desktop — macOS build

- **macOS package**: `Delegatum-macOS.zip` — a self-contained `Delegatum.app` for Apple Silicon (PyInstaller bundle, native WKWebView window via pywebview), built and ad-hoc signed by CI on macOS runners, attached to each GitHub release alongside `Delegatum-Windows.zip`. Data lives in a `data/` folder next to the app (macOS fallback: `~/Library/Application Support/Delegatum` when the app runs from a read-only location); the zip ships the end-user guides in FR / EN / DE / LB.
- **Desktop launcher**: a `desktop.log` file now records the native-window state (opened / browser fallback) next to the app, for support.

## [2026.09.002] — 2026-09-12

### 🖥️ Delegatum Desktop — standalone Windows application

- **No server, no installer**: a self-contained `Delegatum.exe` (PyInstaller + native WebView window, WebView2) runs the whole application locally — database, API and UI in one window. Data lives in a `data/` folder next to the executable (backup = copy that folder); nothing is sent to the Internet.
- **Bundled frontend**: in desktop mode the backend serves the compiled SPA itself (`SD_STATIC_DIR`, with client-route fallback); the static hook is inert on web deployments — nginx behaviour unchanged.
- **Native file saving**: the embedded WebView silently blocks `<a download>` downloads, so every export (minutes / statistics / election poster PDFs, hours CSV, notifications ZIP and `.eml`) now opens a native “Save as” dialog (new `download.ts` frontend helper routed to `DesktopApi.save_file`).
- **First launch** opens the “Create a staff delegation” screen; a per-installation JWT secret key is generated once and kept in `data/.secret_key`.
- **Windows build & smoke test**: `.github/workflows/desktop-build.yml` (windows-latest) builds the executable, verifies the API + UI + SPA fallback from the bundle and publishes the `Delegatum-Windows.zip` artifact (executable + user guide in FR/EN/DE/LB). The zip is attached to the GitHub release.

## [2026.09.001] — 2026-09-12 (test pre-release)

### 🏛️ Rebranding — StaffDPapp becomes **Delegatum**

- **New name & identity**: the application is now **Delegatum** (formerly "StaffDPapp / Staff Delegation"), consistent with its sister application *Patrimony*. New visual identity — arch emblem, **Delegatum** wordmark and *DATA SOVEREIGNTY* baseline, in navy blue & gold.
- **UI integration**: the full logo lockup replaces the placeholder on the landing page; the emblem marks the header and the login screen; browser favicon and app icons (ICO 16/32/48, PNG, Apple touch icon) are updated. The landing and login screens were compacted to fit a single laptop screen without scrolling (language pills replaced by a compact selector).
- **Brand strings**: application title (frontend, FastAPI, TOTP issuer), notifications CLI, footer and release-update banner. The brand name is no longer translated per locale (all five languages display **Delegatum**).
- **GitHub repository renamed** to `LostInTheBugs/Delegatum` (old URLs redirect automatically); the release-update banner and the footer link point to the new repository.
- No database or API change — upgrading is a rebuild only.

## [2026.08.032-c1] — 2026-08-27

### Fixed
- **🧹 `jwt_revocations` table now self-purges**: the daily `scan_reminders` cron deletes rows older than **48 h** (`DELETE ... WHERE revoked_at < cutoff`) — a `jti` has no purpose left once its token expires (max 24 h), and the table grew unbounded (one row per logout). Idempotent, no impact on active sessions (cutoff is 2× the token lifetime).

## [2026.08.032] — 2026-08-27 (stable)

### Performance & test infrastructure

- **⚙️ Configurable bcrypt cost factor**: `hash_password()` reads the `SD_BCRYPT_ROUNDS` environment variable (default **12** — production behaviour unchanged; the level lives in the salt, so `verify_password()` honours it). The dev test harness runs at 4, cutting the full backend suite from ~8 min 22 s to ~3 min 23 s (−61 %). No production configuration change.
- **🧪 Test modernization**: the 13 legacy `db.query(Model).get(id)` call sites in the backend tests are now SQLAlchemy 2.0 `db.get(Model, id)` — zero `LegacyAPIWarning` (full suite: 327 passed, 2 pre-existing FastAPI `on_event` deprecation warnings).


## [2026.08.031-pre] — 2026-08-24 (test pre-release)

### Security hardening — 13 fixes from the August 2026 review (durcissement sécurité)

- **🗳️ Structural ballot anonymity** (L.413-5): `election_votes` (one row per voter, correlatable with `election_ballots` by insertion order) is replaced by `election_vote_tallies` — aggregated per-candidate counters, **no per-voter row exists**, so a ballot can never be linked to a choice even with full database read access. Migration `20260801_0016` folds existing votes into the counters (totals preserved identically) then drops the offending table; rollback restores one row per vote. Verified on seeded databases (upgrade/downgrade/re-upgrade) and on the deployed test VM (real vote preserved).
- **🔐 JWT revocation**: every token carries a unique `jti` and the account's security version `ver`. `POST /api/auth/logout` revokes the current token (`jwt_revocations` table); `POST /api/auth/revoke-user/{id}` (admin) and member removal revoke **all** tokens of a user immediately — no more 24h grace for compromised or removed accounts. Legacy tokens (no `ver`) are treated as version 0 and die on the first revocation. Migration `20260801_0017`.
- **🔑 JWT signing key guard**: startup is refused with a missing, short (<32 chars) or known-example `SD_SECRET_KEY`; docker-compose fails fast (`${SD_SECRET_KEY:?}`). The old example default is gone — deployments must set a real key (`openssl rand -hex 32`).
- **🛡️ Rate-limit bypass via forged `X-Forwarded-For`**: nginx now overwrites XFF with `$remote_addr` (client-supplied values dropped); `client_ip()` prefers `CF-Connecting-IP` (set by Cloudflare, not by the client).
- **🔒 Passwords**: passlib (unmaintained, breaks on bcrypt ≥ 4.1) replaced by direct bcrypt — same `$2b$` format, existing hashes verify unchanged, malformed hashes return False; bcrypt's silent 72-byte truncation handled explicitly (longer passwords rejected at register / org creation / password change).
- **🔢 Read-code generation**: modulo bias removed (rejection sampling, bytes ≥ 240 redrawn) — each code character is perfectly uniform.
- **⚙️ Scheduler out of the web process**: the 24h daemon thread in `main.py` is gone (it died on restart without catch-up and duplicated per uvicorn worker); the daily compliance/consultation/meeting scans now live in `backend/scripts/scan_reminders.py`, a cron entry point (06:00 UTC on the demo host). One-shot startup scans kept for catch-up (idempotent, no duplicate emails).
- **🖥️ CI**: new `.github/workflows/tests.yml` runs the full backend suite (pytest, 327 tests) and the frontend suite + production build (vitest, 123 tests) on every push and pull request (frontend job on Node 22 — undici requires ≥ 22.1; production builds stay on node:20-alpine).
- **🔧 Deploy & code quality**: `SD_DATABASE_URL` actually overridable in docker-compose (was hardcoded SQLite); `datetime.utcnow()` (deprecated) replaced by the aware-then-naive UTC idiom at all 23 call sites; legacy `db.query(X).get(id)` replaced by `db.get(X, id)` (9 sites); CORS origins overridable via `SD_CORS_ORIGINS` with the trust model documented; README's ballot-anonymity claim corrected (it was false for every released version) and a Security section added.
- Tests: **327 backend** (23 new: secret-key guard, JWT revocation ×8, bcrypt ×7, cron script ×2, CORS ×2) — full suite green on GitHub Actions; **123 frontend**. Both migrations tested up/down on fresh databases, including the real-world trap where `create_all` pre-creates the empty tallies table before the migration runs (idempotent `NOT EXISTS` fold).
- **Deployed** to the test VM (192.0.2.191:3002) and production (staffdpapp.cloudfr.net) on 2026-08-24: migrations applied, production database backed up before deploy, 10 users intact, reminders cron added, old Docker images pruned. ⚠️ The production JWT signing key changed → all existing sessions were invalidated (one re-login per user).

## [2026.08.030] — 2026-08-24 (stable)

### Added — meeting agenda templates with mandatory points (modèles d'ordre du jour)
- **📋 Agenda templates** in the meeting creation form: 4 one-click templates pre-filling the agenda with the legally required and recommended items — **Ordinary meeting** (approval of previous minutes L.416-5, employee complaints L.414-2, items requested by 1/3 of members L.416-2), **Meeting with management** (company life & consultation L.414-3, half-yearly workforce statistics by gender L.414-3, reasoned replies to consultations L.414-1, major changes L.414-3, eco-financial report ≥150 employees L.414-5), **Health & safety** (control rounds, special register countersigned by the department head, risk-assessment consultation — Art. L.414-14), **Equality** (discrimination complaints, gender equality plan, prior opinion on part-time posts — Art. L.414-15, half-yearly statistics by gender L.414-3).
- Each point carries its **article reference in the stored text** and is flagged 🔴 mandatory / ⚪ recommended in the form; every point stays editable, removable and extendable as before (points remain plain text — no schema change, no migration).
- Legal content verified against the consolidated Labour Code on Legilux (applicable 10.03.2026).
- i18n FR/EN/DE/PT/LB (41 new keys, parity: **509 keys per file**). Tests: 6 new frontend — **121 frontend total** (backend suite unchanged, 304).

## [2026.08.029] — 2026-08-20 (test pre-release)

### Added — organization customization: feature modules, company logo, contact page + demo reset (personnalisation, logo, contact, reset démo)
- **🧩 Optional feature modules** (admin toggles in My organisation → "Fonctionnalités activées"): elections, time tracking (Mes heures), notice board, compliance cockpit, consultations, workforce stats + annual report, delegate activities, legal pages (formation/register/protection), contact page. Disabled module → nav links hidden, direct URL access redirected, **backend 403 on every route of the module** (new `require_module()` dependency on 9 routers). Default: all enabled (no behaviour change for existing orgs). Migration `20260801_0014` (part 1: `enabled_modules`).
- **🏷️ Company logo**: admin uploads an image (PNG/JPG/SVG, data URL ≤ 512 KB) shown in the app header on every page AND on the login screen before authentication — the login form takes the organisation identifier (slug, remembered in localStorage) and displays the logo + company name via a new public endpoint `GET /api/organizations/{slug}/public`. `PUT/DELETE /api/organization/logo` (admin).
- **📇 Staff delegation contact page** (`/contact`, link visible to all members): contact email, phone and office hours — editable by the admin in My organisation — plus the bureau table (president, vice-president, secretary, admins).
- **🔄 Demo auto-reset** (`backend/scripts/reset_demo.py`, cron 06:30 UTC on the demo host): every morning all demo accounts' passwords return to `demo123456`, TOTP is disabled, and the vault envelope is restored to the originally captured one — the vault re-locks to its demo password **without losing encrypted minutes** (same DEK, envelope swap only; the server never sees passwords — `reset_envelope` stores the encrypted envelope). Migration `20260801_0015`.
- **📚 Demo seed data** (`backend/scripts/seed_demo_data.py`, idempotent): 7 sample meetings (6 in 2026, 3 with direction — compliance green), 2 consultations (1 pending, 1 closed with answer), designated delegates (Marc 🛡️, Laura ⚖️) + 3 activities, semester workforce stats S1 2026, pinned notice, compliance events (plenary, bureau names), current-month hours, and an announced election with 2 eligible candidates.
- **🧹 Bug fixes**: `queue_email` idempotence contract restored (returned the existing outbox row instead of `None`, inflating reminder counters); compliance-reminder scan fixed (`WorkforceStat` has no `year` column — filter by `semester`; `recipient_name` must be in the template context); migration `20260801_0013` made idempotent (missing guards would crash fresh deployments).
- **🌍 Language picker on the landing page**: the visitor picks the UI language before choosing an action (login / create access / create delegation); on login the chosen language is **synced to the account settings** if they differ (both plain login and MFA paths). Dashboard delegation card suffixes translated (employees/delegates).
- Tests: 7 new backend (modules, logo, contact) — **303 total**; frontend 115 total. i18n FR/EN/DE/PT/LB (parity: 465 keys).

## [2026.08.027] — 2026-08-19 (test pre-release)

### Added — Lëtzebuergesch (Luxembourgish) interface language
- **🇱🇺 New language: Lëtzebuergesch** — full UI translation (384 keys, parity with FR/EN/DE/PT verified programmatically), selectable in the language picker (Profile + login screen) and persisted per user (backend accepts `lb`).
- Legal terms follow official Luxembourgish usage (*Personalvertriedung*, *Plenierversammlung*, *Recuperatiounsschlëssel*, *Walbarkeet*, *Schwarzt Brëtt*…); article numbers stay in French (L.414-16…).
- No schema change (no migration). Tests: backend auth language validation extended to `lb` — 284 total.

## [2026.08.025] — 2026-08-19 (test pre-release)

### Added — virtual notice board, compliance cockpit, elections module (tableau d'affichage, conformité, élections)
- **📌 Virtual notice board** (`/notices`, Art. L.414-16 — verified on Legilux 2026-08-19: posting on supports accessible to staff, *including electronic ones*): the delegation, the safety/health delegate and the equality delegate may post (admin, bureau, `is_delegue_securite_sante`, `is_delegue_egalite`); **all staff including plain employees read the board** (no write access); title + body + pin; edit/delete by author or bureau; org isolation. Migration `20260801_0010`.
- **⚖️ Compliance cockpit** (`/compliance`): live status of 10 legal obligations aggregated from real app data — annual meetings L.415-6 (6/year, 3 with direction), plenary assembly L.415-7 (1/year, logged), semester workforce stats L.414-3, consultations with overdue tracking L.414-3, validated minutes L.416-5, designated delegates L.414-14/15, bureau names communicated to the head of company L.416-1 (3-day rule, logged), election renewal window L.413-2 (Feb 1–Mar 31), eco-financial reports L.414-5 (≥150 employees, 2/year, logged), notice board activity L.414-16. Bureau/admin log events (plenary, eco report, names communication) with history. Migration `20260801_0011`.
- **🗳️ Elections module** (`/elections`, L.413-1 to L.413-6): full cycle — announcement poster (PDF, L.413-2), candidacies with **automatic eligibility check** (L.413-4: 18yo, 12-month seniority, honor declaration on exclusions), **anonymous secret ballot by construction** (identity in `election_ballots`, choice in `election_votes` — no join possible, verified by test), d'Hondt proportional tally (≥100 employees) or relative majority (<100), titulaires + suppléants per list, constitutive meeting reminder (L.416-1). Bureau/admin manage, all members vote once. Migration `20260801_0012`.
- Tests: 15 new (notices + compliance) + 6 new (elections) — **293 total**. Frontend i18n FR/EN/DE/PT for all three modules.

## [2026.08.023] — 2026-08-19 (test pre-release)

### Added — mass invitations + member lifecycle (invitation en masse, gestion des membres)
- **👥 Mass invitations** (admin dashboard): paste one `email;first;last` per line (semicolon or comma separated) → one unique invitation code per person, shown once with a per-line copy button. Per-line results never fail the whole batch: ✅ created / ⚠️ duplicate (existing account, pending invitation, or same batch) / ❌ invalid line. Batch capped at 200.
- **Mass-invited users are plain employees** (`delegue_status=employe`, role member) — the rule forcing every non-elected employee to be a sécurité/santé designated delegate is relaxed (égalité → elected and non-elected → no bureau function rules are kept). This unblocks real employee accounts (e.g. for anonymous surveys).
- **🗑️ Remove member** (`DELETE /api/organization/members/{id}`, admin): soft-delete (`is_active=False`) — login and API blocked, member disappears from lists, history (minutes, hours, meetings) stays intact. Guards: cannot remove yourself, cannot remove the last admin, cross-org targets → 404.
- **Batch invitation codes** use a lighter Argon2id (16 MiB, time_cost 1 — codes carry ~130 bits of entropy so brute force stays infeasible; parameters are embedded in the hash, so the standard verifier accepts them). 200 invitations now take seconds instead of minutes.
- No schema change (no migration). Tests: 12 new backend (admin-only, employee creation, duplicates, partial invalid lines, batch cap, relaxed rule, remove member flow/guards) — 263 total. Frontend i18n FR/EN/DE/PT.

## [2026.08.021] — 2026-08-14 (test pre-release)

### Added — designated delegates activities module (activités des délégués désignés)
- **🛡️ New "Activités délégués" page** (`/delegate-activities`): control tours, enquiries, trainings, reports (sécurité/santé L.414-14) and actions, awareness sessions, trainings, reports (égalité L.414-15) — dated, described, archived per year with category/domain filters.
- **Access rules**: every member reads; the designated delegate logs their own activities; bureau members log for any designated delegate; only the author or bureau deletes. Category/domain coherence validated (422), target must be currently designated (400).
- **Annual report integration**: designated-delegate rows now show the yearly activity count + breakdown by category (PDF table gains an "Activités" column).
- Migration `20260801_0009` (delegate_activities). Tests: 7 new backend (read/write rules, self-only for non-bureau delegates, bureau for any, non-designated rejected, category/domain 422, delete rules, year filter) — 251 total; frontend 115 total. i18n FR/EN/DE/PT.

## [2026.08.020] — 2026-08-14 (test pre-release)

### Added — annual activity report (rapport d'activité annuel)
- **`GET /api/stats/annual-report?year=YYYY`** (bureau/admin): one-year aggregation — workforce by sex (L.414-3), delegation hours by category and per member (L.415-5), meetings (total + with direction, L.415-6), consultations (total + answered, L.414-3), **designated delegates** (sécurité/santé L.414-14, égalité L.414-15): declared hours per delegate + legal credits (equality monthly credit by workforce bracket, safety training 40h/mandate).
- **📄 "Rapport d'activité annuel" button** on the statistics page with a year selector: single A4 PDF (embedded Unicode font, purged metadata) covering the 5 sections.
- No schema change (no migration). Tests: 6 new backend (bureau-only 403, year 422, aggregates, designated delegates, credit brackets) — 244 total; 4 new frontend (valid PDF, all sections present, empty year, metadata purge) — 115 total.

## [2026.08.019] — 2026-08-14 (test pre-release)

### Added — vault recovery key (coffre : clé de récupération)
- **Recovery key**: a one-time-displayed key (`XXXX-XXXX-XXXX-XXXX`, 128-bit) generated at vault creation or on demand, unlocking the vault when the password is forgotten and letting the user set a new password — **zero data loss, zero security compromise**: the server only stores the opaque envelope (PBKDF2-SHA256 wrapped DEK), never the key itself.
- **Unlock overlay**: "Forgot password? → Use my recovery key" link (only when configured), then a guided new-password step (DEK re-wrapped client-side).
- **Organization settings**: manage section — generate / replace (invalidates the previous key) / revoke, with a clear one-time display + storage warning.
- Migration `20260801_0008` (4 optional columns on vault_keys). Tests backend (PUT/DELETE, bureau-only, size guards, status reporting, replace semantics) — 238 total; frontend (format, wrap/unwrap roundtrip, wrong key, uniqueness) — 111 total. i18n FR/EN/DE/PT.

## [2026.08.018] — 2026-08-14 (test pre-release)

### Added — minutes archive
- **📚 Archive page** (`/archive`): metadata library of all delegation minutes — meeting title/date, status badge (draft/validated), author, validator + validation date, 🔒 marker for encrypted content (vault). Search by meeting title + status filter.
- **`GET /api/minutes`**: archive endpoint returning metadata ONLY — never section content (even ciphertext stays out of the list).
- Clicking a row opens the existing minutes detail page (content decrypts in-browser when the vault is unlocked).
- Tests backend (metadata only, no content in payload, validated info) — 229 total. i18n FR/EN/DE/PT.

## [2026.08.017] — 2026-08-14 (stable)

Stable release validated by the user — same features as v2026.08.016
(test pre-release). See the 2026.08.016 section for full details.

## [2026.08.016] — 2026-08-14 (test pre-release)

### Added — workforce statistics PDF report
- **🖨️ Report PDF button** on the statistics page: A4 document with the organisation name, the semiannual table (semester, men, women, total, %), a cumulative total row and the legal L.414-3 quote in the footer.
- Generated client-side (pdf-lib + embedded Unicode font), metadata purged like the minutes PDF. Tests: PDF validity, text content, metadata purge, empty history — 105 frontend tests total.

## [2026.08.015] — 2026-08-14 (stable)

Stable release validated by the user — same features as v2026.08.014
(test pre-release). See the 2026.08.014 section for full details.

## [2026.08.014] — 2026-08-14 (test pre-release)

### Added — hours CSV export
- **`GET /api/time/export?month=YYYY-MM`**: CSV export (UTF-8 BOM, Excel-ready) — members export only their own entries; board/admin export the whole delegation with member name/email columns.
- **Buttons on "My hours"**: ⬇️ Export (mine) for everyone, ⬇️ Export delegation (board only), respecting the month filter. Invalid month → 422.
- Tests backend (member isolation, board global export, CSV validity, 422) — 226 total.

## [2026.08.013] — 2026-08-14 (test pre-release)

### Added — dashboard vitrine (overview widgets)
- **Overview cards** on the dashboard: annual meetings (count vs. the 6/year legal minimum, management-invited count vs. 3, next upcoming meeting), consultations (pending, overdue badge ⚠️, received/closed), hours logged this month vs. credit, latest workforce-by-sex with ratio bar, delegation members (titular/deputies).
- i18n FR/EN/DE/PT. No backend change (reuses existing endpoints).

## [2026.08.012] — 2026-08-14 (stable)

Stable release validated by the user — same features as v2026.08.011
(test pre-release). See the 2026.08.011 section for full details.

## [2026.08.011] — 2026-08-14 (test pre-release)

### Added — semiannual workforce statistics (L.414-3)
- **Statistics page** (`/workforce-stats`): the semiannual workforce statistics broken down by sex that the employer must compile and communicate to the staff delegation (Art. L.414-3).
- **Latest semester card**: men / women / total with a visual ratio bar (percentages).
- **Report history**: table of all published semesters (S1/S2), board can add, edit and delete reports (one entry per semester — 409 on duplicates, validated format `YYYY-1`/`YYYY-2`).
- **Access control**: visible by all members; creation, edition and deletion reserved to the board (president, vice-president, secretary) and admins.
- i18n FR/EN/DE/PT + nav link, tests backend (CRUD, permissions, IDOR, validation) and frontend.

### Migration
- Alembic `20260801_0007` (idempotent): `workforce_stats` table.

## [2026.08.010] — 2026-08-14 (stable)

Stable release validated by the user — same features as v2026.08.009
(test pre-release). See the 2026.08.009 section for full details.

## [2026.08.009] — 2026-08-14 (test pre-release)

### Added — L.414-3 consultations tracking
- **Consultations page** (`/consultations`): track the delegation's consultations with the employer (Art. L.414-3 of the Labour Code) — opinions and proposals on working conditions, internal rules, working time, pension scheme, training plans, internal reassignment, plus prior information/consultation (collective redundancies, transfers, temporary agency workers).
- **13 legal domains** (working conditions, internal rules, working time, pension, training, reassignment, collective redundancies, transfer, agency workers, social works, gender statistics, telework/disconnection, other).
- **Legal rules enforced**: internal rules → employer's decision due within **2 months** (response deadline auto-set to +60 days); **motivated answer required** to close a consultation (L.414-1: consultation = exchange of views + motivated answer — 422 without it); overdue deadline flagged in the UI and in stats.
- **Access control**: visible by all members; creation, answer recording, closing and deletion reserved to the board (president, vice-president, secretary) and admins.
- **Notifications**: `consultation_created` email to the direction (via the existing outbox, direction email from config) + `consultation_reminder` when the response deadline is exceeded (max 1 reminder/day per consultation, scanned at startup). Templates FR/EN/DE/PT.
- Stats badges: total / pending / **overdue ⚠️** / answers received / closed.

### Migration
- Alembic `20260801_0006` (idempotent): `consultations` table.

## [2026.08.008] — 2026-08-13 (stable)

Stable release validated by the user — same features as v2026.08.007
(test pre-release). See the 2026.08.007 section for full details.

## [2026.08.007] — 2026-08-13 (test pre-release)

### Added — Email notifications (configured by the delegation administrator)
- **3 delivery modes**, interchangeable without changing the app:
  1. **`.eml` files** (no SMTP required): individual download + batch export — for "internal server without SMTP access"
  2. **SMTP**: direct send (STARTTLS/SSL, with or without auth), automatic retry, test email
  3. **Standalone**: JSON export + `email_sender.py` CLI (Python stdlib) runnable on any machine with SMTP access
- **Single outbox queue**: statuses (ready/sent/failed/cancelled), retry, cancel, manual marking (standalone mode)
- **Triggers**: meeting invitation (members + management), reminder J-X before meeting, member invitation (with the code), **validated minutes → management** (secure link), **validated minutes → whole delegation**
- **Secure minutes sharing with management**: `/p/<token>` link + reading code — the server never sees plaintext (DEK wrapped under the code, decrypted in the recipient's browser), 14-day expiry, revocation, reader-side PDF export
- Multilingual templates FR/EN/DE/PT (recipient's language)
- **"New version available" banner** (GitHub releases) — the app's only external link

### Migration
- Alembic `20260801_0005` (idempotent): `email_configs`, `email_outbox`, `minute_share_links` tables

## [2026.08.006-c2] — 2026-08-13

### Fixed
- **Direction preview unusable with an active vault**: `direction_preview` returned the HMAC digest (32 bytes) instead of the ciphertext for encrypted sections → silent AES-GCM DOMException, modal never shown, PDF export blocked. The preview now returns the `partage` sections as-is (ciphertext + nonce), continuous renumbering preserved (no total count leak). +1 regression test (193 backend).

## [2026.08.006-c1] — 2026-08-13

### Fixed
- **New sections sent in clear text when the vault is active**: `prepareSectionsForSave` routed unwrapped sections (`_encrypted: null`) as plaintext → server rejected them (422) → impossible to add a section with an active vault. New sections are now encrypted as soon as the vault is active (`vault.status !== 'disabled'`), fail-closed (`VaultLockedError` if locked). +2 tests (91 frontend).

## [2026.08.006] — 2026-08-12

### Added
- **Minutes vault**: optional end-to-end encryption per organization (`pv_vault_enabled`). Section contents are AES-256-GCM encrypted in the browser; the server never sees plaintext.
- **Key envelope**: each member derives a KEK via Argon2id from their password. The DEK is generated in the browser and never exists in clear outside of it.
- **Unlock UI**: vault status badge (locked/unlocked/disabled), password unlock form, vault creation by a board member with irreversibility warning.
- **Secure invitations**: 26-character Crockford base32 invitation code (~130 bits), hashed server-side (Argon2id). The code is shown only once. The key envelope travels with the invitation, encrypted under the code.
- **Transparent minutes encryption**: on load, encrypted sections are decrypted with the session DEK. On save, only modified sections are re-encrypted (random nonce per section). The `content_digest` (HMAC-SHA256 of plaintext, keyed by DEK) lets the server detect changes without seeing content.
- **PDF export with vault**: direction preview sections are decrypted before PDF export. Export impossible while the vault is locked (no blank PDF, no ciphertext transmitted).
- **Neutral titles hint**: subtle reminder in the UI when the vault is active, suggesting neutral section headings (titles remain in clear text).
- **Idempotent Alembic migrations**: compatible with the app's `create_all`, app/migration startup order no longer matters.

### Fixed
- **Browser bundle crashed**: `require('@pdf-lib/fontkit')` left as CJS in the bundle → `ReferenceError: require is not defined` → blank page. Clean ESM import, embedded DejaVuSans font.
- **MFA bypass**: `get_current_user` rejects temporary MFA tokens (`mfa: true`). An explicit `typ` claim (`access` / `mfa_pending`) is verified.
- **Mandatory CAPTCHA**: `captcha_id` and `captcha_answer` are required in the Pydantic schemas on `/login`, `/join` and `/organizations`.
- **Invitation code bound to email**: `join_organization` filters on `code` AND `email`, preventing identity theft via an intercepted code.

### Changed
- **Sectioned minutes**: a minute is made of sections marked `interne` or `partage`. The management version is a projection, never stored.
- **Double validation**: minute validation is blocked for the author; only another board member can validate.
- **Management PDF export**: generated client-side (`pdf-lib`), purged metadata, continuous numbering, fail-closed filter on `visibility: 'partage'`.
- **Alembic**: migrations for `minutes`, `minute_sections`, `minute_publications`, `vault_keys` tables and the `code_hash` column on `invitations` (9 existing invitations migrated without loss).

## [2026.08.004] — 2026-08-12

### Added
- **Rate limiting** (anti brute-force): login and join 10 attempts/15 min/IP, mfa/login 10/15 min/IP, organization creation 5/1h/IP → HTTP 429
- **TOTP lockout**: 5 invalid codes → account blocked for 15 minutes (`totp_failed_attempts`, `totp_locked_until` columns)
- **Invitation expiry**: 30 days (`invitations.expires_at`, backfill +30 days on existing ones)
- **Password policy**: minimum 8 characters (backend + frontend forms)
- **Alembic migration** `4b6d8e9f0a1c` (chain: baseline → lowercase emails → hardening) — no more volume deletion on schema changes
- **13 hardening tests** (117 total)

### Changed
- Deployment: `alembic stamp 31140e6e07a7` + `upgrade head` instead of deleting the volume

## [2026.08.002] — 2026-08-12

### Added
- Backend test suite (104 tests: security, legal scales, MFA, CAPTCHA, emails) — merge of the `fix/securite-auth` branch
- Alembic migration (baseline + lowercase email normalization)

### Fixed
- **Broken meeting stats**: `/api/meetings/stats` returned 422 (route ordering) — the banner displayed `undefined/6`
- **Bypassable CAPTCHA**: now mandatory backend-side on login/join/organization creation (422 without captcha)
- **MFA bypass**: MFA-pending tokens (`typ=mfa_pending`) can no longer access protected routes
- **Invitation**: the code is now bound to the email (impossible to join with another identity)
- **L.412-1 scale >5500 employees**: rounded down (full 500-slice), per the official text
- **Email normalization**: case-insensitive comparison (login with `Sophie@Demo.lu` accepted)
- **Frontend version aligned**: `index.html` and footer still displayed 2026.07.001

## [2026.08.001] — 2026-08-01

### Added
- `VERSION` file at the root containing version `2026.08.001`
- `CHANGELOG.md` with version tracking
- `SD_PORT` environment variable for the backend listening port

### Changed
- Project version unified to `2026.08.001` in all manifests (`package.json`, `app/main.py`)
- Default backend listening port: `8000` → `8005`
- Backend Dockerfile: the port is now overridable via `${SD_PORT:-8005}` instead of hardcoded
- `.env.example`: added `SD_PORT=8005`
- `docker-compose.yml`: added `SD_PORT` in the backend environment variables
- `frontend/nginx.conf`: API proxy to the backend on port `8005`
- `frontend/vite.config.ts`: development proxy to `localhost:8005`
- `README.md`: enriched with current version, GitHub releases link, full configuration, dependencies

### Fixed
- Port consistency across all configuration files (Docker, dev, nginx, vite)
