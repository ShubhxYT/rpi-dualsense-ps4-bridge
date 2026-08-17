# PS5 Controller and PS4 bridge dashboard

An isolated Streamlit interface for scanning, pairing, trusting, and connecting
a Bluetooth DualSense on the Raspberry Pi. It also exposes the authenticated
bridge's runtime input gate in the sidebar. Turning inputs off sends a neutral
state without disconnecting the USB controller.

Run on the Pi:

```sh
cd ~/ps5-controller-ui
source ~/.venvs/ps5-controller-ui/bin/activate
streamlit run app.py --server.address 0.0.0.0
```

Open `http://<pi-ip>:8501`, put the controller into pairing mode (hold **PS + Create** until it flashes), scan, select it, and click **Pair, trust, and connect**.

With the included nginx configuration, the dashboard is available at
`http://<pi-ip>/` without specifying a port. The live controller tester runs as
a separate read-only service on port 8505.
