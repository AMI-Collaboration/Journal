(define (problem prepare_drinks_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    robot3 - robot
    robot4 - robot
    drinks - object
    fridge - object
  )
  (:init
    (at-location drinks fridge)
    (not (inaction robot1)) ; Robot1 is not inactive, allowing it to act.
    (inaction robot3)
    (inaction robot4)
  )
  (:goal
    (and
      (holding robot1 drinks)
    )
  )
)