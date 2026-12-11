"""Run the Python download coordinator."""
# Import sys for use in this module.
import sys
# Import main for use in this module.
from async_downloads import main

# Keep this convenient entry point while sharing the coordinator CLI and its
# locking, submission, polling, and recovery behavior.
if __name__ == '__main__':
    # Call sys.argv.insert to perform this step.
    sys.argv.insert(1, 'run')
    # Call main to perform this step.
    main()
