# Deploy SILENT EDGE AI to your phone

The repository includes a Render Blueprint in `render.yaml`. It creates one Docker web service on Render's Free plan.

## One-time setup

1. Open the Render deployment link for the `foundation` branch:
   https://render.com/deploy?repo=https://github.com/Acexon1212/SILENTEDGE-AI/tree/foundation
2. Sign in or create a free Render account, then connect GitHub and select this repository.
3. Review the Blueprint. Confirm the web service is set to the **Free** plan. Do not add a payment method or upgrade.
4. Add these environment variables when Render asks:
   - `SIFTINGIO_API_KEY`: the rotated SiftingIO key already used by the GitHub Actions secret. Enter it directly in Render's secret field; never commit it to Git.
   - `SILENT_EDGE_DASHBOARD_USERNAME`: choose a dashboard login username.
   - `SILENT_EDGE_DASHBOARD_PASSWORD`: choose a unique, strong dashboard password.
5. Deploy the Blueprint. Wait until the service reports **Live**, then open its `.onrender.com` URL on your phone and sign in.

## Free-plan behavior

- Render documents a free web-service allowance of 750 instance-hours per workspace per month and says no credit card is required to create a Free instance.
- A Free web service sleeps after 15 minutes without inbound traffic. The dashboard polls its API while open, so it stays active during use; the first visit after sleeping can take about a minute to wake.
- Free services can restart, and usage limits apply. If you do not add a payment method, Render says services are suspended rather than charging for usage beyond included limits.
- This is a hobby/free-tier deployment, not a guaranteed 24/7 production host.

The dashboard is read-only. It does not place trades or expose the SiftingIO key to the browser. Use HTTPS (Render provides it) and keep the dashboard password private.
