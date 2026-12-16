(define (problem provide_water_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    Sink - object
    Container - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location Sink counterTop)
    (at-location Container counterTop)
    (inaction robot1)
  )
  (:goal
    (and
      (holding robot1 Container)
    )
  )
)