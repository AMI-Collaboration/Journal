(define (problem bring_warm_drink_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    mug - object
    coffeeMachine - object
    kettle - object
    sinkBasin - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location mug sinkBasin)
    (at-location coffeeMachine counterTop)
    (at-location kettle counterTop)
  )
  (:goal
    (and
      (holding robot1 mug) ; Assuming a goal related to holding an object, adjust as needed.
      (cleaned robot1 mug) ; Assuming a goal related to cleaning an object, adjust as needed.
    )
  )
)