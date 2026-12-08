"""Start the whole CabinGuard Phase 2 bench and open the dashboard.

    python run_demo.py                 everything simulated except what you plug in
    python run_demo.py --webcam        use the laptop webcam as the cabin camera
    python run_demo.py --radar COM5    use the MR60BHA2 radar kit on that serial port
    python run_demo.py --carla --traffic 8   drive in CARLA (start CarlaUE4.exe first) with 8 other cars
    python run_demo.py --gateway COM6 --no-vmc --real-sensors
                                       real CAN bus: ESP32 gateway, real VMC board, real wheel/seat node
"""
from cabinguard.control_center import main

if __name__ == "__main__":
    main()
