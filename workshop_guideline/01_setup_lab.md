# Lab 1: Setup

**Time: 30 minutes.** This includes Codespaces, environment setup and offline verification. GitHub, Copilot and Foundry accounts must already be provisioned.

## Fork and open the workspace

1. Open the [workshop repository](https://github.com/edsml-kl121/github_copilot_foundry_ap_verification_workshop), choose **Fork > Create a new fork**, and create it under your GitHub account. Keep the `main` branch.
2. Before creating a Codespace, open your GitHub profile menu > **Settings > Codespaces** ([personal settings](https://github.com/settings/codespaces)). Change **Default idle timeout** from **30** to **180 minutes**, then **Save**.
3. Return to **your fork**, select `main`, and choose **Code > Codespaces > Create codespace on main**.

The [timeout setting](https://docs.github.com/en/codespaces/setting-your-user-preferences/setting-your-timeout-period-for-github-codespaces) applies to **new** Codespaces. If yours was already created, commit and push any changes before creating a new one with the updated timeout. Organization policy may enforce a shorter timeout. Longer idle time uses more billable compute or included quota; stop your Codespace when the workshop ends.

![GitHub repository with the Code menu open to Codespaces](../images/setup_code_space.png)

In Codespaces, confirm GitHub Copilot is signed in. For a local machine, install VS Code, Python 3.11+ and Node.js 22+, then clone **your fork**.

## Install Python dependencies

Open a terminal at the repository root. Create and activate a virtual environment, then install the workshop dependencies **before running any lab scripts**:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

In each new terminal, run `source .venv/bin/activate` again. On Windows PowerShell, use `python -m venv .venv` and `.venv\Scripts\Activate.ps1`.

The root `requirements.txt` contains Python packages. [data/requirements.md](../data/requirements.md) describes the app requirements, not dependencies.

## Connect to Foundry

1. Sign in at [portal.azure.com](https://portal.azure.com) with the account provided by the instructor. Complete your organization's MFA prompts if asked.

   ![Example Microsoft Authenticator setup prompt](../images/lab1-azure-sign-in.png)
   ![Example Azure portal home page after sign-in](../images/lab1-azure-portal.png)

2. Open [ai.azure.com](https://ai.azure.com) and select the instructor-provided Foundry project. Confirm the chat deployment is ready under **Build > Models**. Ask the instructor if you cannot access it.

   If you have Azure portal access to the workshop resource group, you can also find the Foundry resource under **Resource groups**. This example has identifying details removed:

   ![Example Azure resource group containing Foundry resources](../images/lab1-azure-resource-group.png)

Never share passwords, API keys, MFA enrollment QR codes or recovery codes in chat or screenshots.

Copy `.env.template` to `.env` and fill in the endpoint, key and deployment values provided by the instructor:

```bash
cp .env.template .env
```

With the virtual environment active, check configuration:

```bash
python src/scripts/00_check_setup.py
```

If a package is missing, confirm the virtual environment is active and rerun `python -m pip install -r requirements.txt`. Ask the instructor if installation fails.

The labs use the prebuilt Content Understanding Layout analyzer; no CU model defaults or custom analyzer setup is needed.

## Verify offline

```bash
python -m unittest discover -s src/scripts -p 'test_*.py'
python src/scripts/05_ap_verification_pipeline.py --offline
```

Expected outcomes: SOS and ENG **APPROVED**; TTS, BEL and CMP **ON HOLD**. These are synthetic workshop fixtures, not client rules.

**Checkpoint:** environment check and tests pass. Continue to [Lab 2](02_capabilities_lab.md).
