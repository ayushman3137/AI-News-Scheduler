"""Manual collection and ranking CLI. Scheduled Gmail handoff uses news_scheduler.delivery."""
import argparse
from news_scheduler.editor import process
from news_scheduler.collector import collect
from news_scheduler.database import init
from news_scheduler.health import doctor, logger
from news_scheduler.feeds import check_feeds

def main():
    parser = argparse.ArgumentParser()
    actions = {'rank':process,'collect':collect,'init':init,'migrate':init,'doctor':doctor,'probe':check_feeds}
    parser.add_argument('command', choices=actions)
    command = parser.parse_args().command
    log = logger()
    try:
        status = actions[command]() or 0
    except Exception as exc:
        log.error('%s failed: %s',command,type(exc).__name__)
        raise
    log.info('%s exit=%d',command,status)
    return status

if __name__ == '__main__':
    raise SystemExit(main())
