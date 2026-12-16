(define (problem turn_off_appliances_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    oven - object
    microwave - object
    toaster - object
    coffeemachine - object
    countertop - object
  )
  (:init
    (at robot1 countertop)
    (switch-on robot1 oven)
    (switch-on robot1 microwave)
    (switch-on robot1 toaster)
    (switch-on robot1 coffeemachine)
    (not (inaction robot1))
  )
  (:goal
    (and
      (switch-off robot1 oven)
      (switch-off robot1 microwave)
      (switch-off robot1 toaster)
      (switch-off robot1 coffeemachine)
    )
  )
)